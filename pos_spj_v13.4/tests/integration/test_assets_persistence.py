"""SDLC-ASSET-010 — persistencia del EAM sobre SQLite real (cadena completa de migraciones).

Esquema born-clean (UUIDv7 TEXT, sin REAL), migración 450 registrada, repositorios
de activo/categoría/ubicación/etiqueta, unidad de trabajo, concurrencia optimista
por ``version`` y folio operativo configurable por sucursal (decisión 2026-11-02:
por sucursal; lo configura el gerente).
"""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.entities.asset_category import AssetCategory
from backend.domain.assets.entities.asset_location import AssetLocation
from backend.domain.assets.entities.asset_tag import AssetTag
from backend.domain.assets.enums import (
    AssetCondition,
    AssetCriticality,
    AssetLocationType,
    AssetStatus,
    AssetTagStatus,
)
from backend.domain.assets.exceptions import (
    AssetAlreadyExistsError,
    AssetConcurrencyError,
    AssetTagDuplicateError,
    DuplicateOperationError,
)
from backend.domain.assets.value_objects.asset_number_format import AssetNumberFormat
from backend.infrastructure.db.repositories.assets import (
    AssetNumberGenerator,
    AssetsUnitOfWork,
    SqliteAssetCategoryRepository,
    SqliteAssetLocationRepository,
    SqliteAssetNumberSettingsRepository,
    SqliteAssetRepository,
    SqliteAssetTagRepository,
)
from backend.infrastructure.db.schema.assets_schema import ASSET_TABLES, SEED_CATEGORIES
from backend.shared.ids import is_uuidv7, new_uuid


@pytest.fixture(scope="module")
def _migrated():
    import migrations.m000_base_schema as base
    from migrations import engine as migrator

    conn = sqlite3.connect(":memory:")
    base.up(conn)
    conn.commit()
    migrator.up(conn)
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def conn(_migrated):
    mem = sqlite3.connect(":memory:")
    _migrated.backup(mem)
    mem.execute("PRAGMA foreign_keys=ON")
    yield mem
    mem.close()


def _branch(conn, code: str | None = None) -> str:
    branch_id = new_uuid()
    conn.execute("INSERT INTO sucursales (id, nombre) VALUES (?, 'Sucursal')", (branch_id,))
    if code:
        conn.execute("INSERT INTO branch_profiles (id, branch_id, code, name, created_at,"
                     " updated_at) VALUES (?,?,?,?,'x','x')",
                     (new_uuid(), branch_id, code, "Sucursal"))
    return branch_id


def _category(conn) -> AssetCategory:
    return SqliteAssetCategoryRepository(conn).get_by_code("TECNOLOGIA")


def _asset(conn, branch_id: str, number: str = "ACT-000001", **extra) -> Asset:
    return Asset.create(number, "Báscula", _category(conn).id, new_uuid(),
                        created_by_user_id=new_uuid(), origin_branch_id=branch_id, **extra)


# ── esquema y migración ──────────────────────────────────────────────────────
class TestSchema:
    def test_migration_450_registered_and_run(self, conn):
        from migrations import engine as migrator

        assert "450" in {m.version for m in migrator.MIGRATIONS}
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE version='450'").fetchone()

    def test_tables_exist_with_text_uuid_pk_and_no_real(self, conn):
        for table in ASSET_TABLES:
            info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
            assert info, f"falta la tabla {table}"
            pk = [r for r in info if r[5]]
            assert len(pk) == 1 and pk[0][1] == "id" and pk[0][2].upper() == "TEXT" and pk[0][3] == 1
            assert not [r[1] for r in info if (r[2] or "").upper() in ("REAL", "FLOAT", "DOUBLE")]

    def test_seed_categories_are_configurable_data(self, conn):
        rows = conn.execute("SELECT id, code FROM asset_categories").fetchall()
        assert {code for _, code in rows} >= {code for code, _ in SEED_CATEGORIES}
        assert all(is_uuidv7(row_id) for row_id, _ in rows)

    def test_migration_is_idempotent(self, conn):
        import importlib

        mod = importlib.import_module("migrations.standalone.450_assets_registry_schema")
        before = conn.execute("SELECT COUNT(*) FROM asset_categories").fetchone()[0]
        mod.run(conn)
        assert conn.execute("SELECT COUNT(*) FROM asset_categories").fetchone()[0] == before

    def test_rejects_non_uuid_id(self, conn):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO asset_categories (id, code, name, status, created_at,"
                         " updated_at) VALUES ('1','X','X','ACTIVE','x','x')")


# ── categorías y ubicaciones ─────────────────────────────────────────────────
class TestCategoriesAndLocations:
    def test_category_roundtrip_and_duplicate_code(self, conn):
        repo = SqliteAssetCategoryRepository(conn)
        cat = AssetCategory.create("Cocina", "COCINA")
        repo.save(cat)
        assert repo.get(cat.id).name == "Cocina"
        assert repo.get_by_code("cocina").id == cat.id
        cat.deactivate()
        repo.update(cat)
        assert cat.id not in {c.id for c in repo.list_active()}
        assert cat.id in {c.id for c in repo.list_all()}
        with pytest.raises(AssetAlreadyExistsError):
            repo.save(AssetCategory.create("Otra cocina", "COCINA"))

    def test_location_hierarchy(self, conn):
        branch = _branch(conn)
        repo = SqliteAssetLocationRepository(conn)
        root = AssetLocation.create(None, "EMP", "Empresa", AssetLocationType.COMPANY)
        suc = AssetLocation.create(branch, "SUC", "Sucursal", AssetLocationType.BRANCH,
                                   parent_location_id=root.id)
        area = AssetLocation.create(branch, "COC", "Cocina", AssetLocationType.AREA,
                                    parent_location_id=suc.id)
        for loc in (root, suc, area):
            repo.save(loc)
        assert repo.get(root.id).branch_id is None
        assert {loc.id for loc in repo.list_by_branch(branch)} == {suc.id, area.id}
        assert [loc.id for loc in repo.list_children(suc.id)] == [area.id]
        area.deactivate()
        repo.update(area)
        assert not repo.get(area.id).is_active()
        with pytest.raises(AssetAlreadyExistsError):
            repo.save(AssetLocation.create(branch, "COC", "Otra", AssetLocationType.AREA,
                                           parent_location_id=suc.id))


# ── activos ──────────────────────────────────────────────────────────────────
class TestAssetRepository:
    def test_roundtrip_all_fields(self, conn):
        branch = _branch(conn)
        repo = SqliteAssetRepository(conn)
        asset = _asset(conn, branch, serial_number="SN-1", manufacturer="Torrey",
                       acquisition_date=date(2026, 1, 15), expected_useful_life_months=60,
                       criticality=AssetCriticality.HIGH, custodian_user_id="u-cust")
        repo.save(asset)
        loaded = repo.get(asset.id)
        assert loaded == asset
        assert loaded.acquisition_date == date(2026, 1, 15)
        assert repo.get_by_asset_number("ACT-000001").id == asset.id
        assert repo.find_by_operation_id(asset.operation_id).id == asset.id
        assert [a.id for a in repo.list_by_branch(branch)] == [asset.id]
        assert [a.id for a in repo.list_by_custodian("u-cust")] == [asset.id]
        assert asset.id in {a.id for a in repo.list_all()}

    def test_unique_operation_number_and_serial(self, conn):
        branch = _branch(conn)
        repo = SqliteAssetRepository(conn)
        first = _asset(conn, branch, "ACT-1", serial_number="SN-9")
        repo.save(first)
        dup_op = _asset(conn, branch, "ACT-2")
        dup_op.operation_id = first.operation_id
        with pytest.raises(DuplicateOperationError):
            repo.save(dup_op)
        with pytest.raises(AssetAlreadyExistsError):
            repo.save(_asset(conn, branch, "ACT-1"))
        with pytest.raises(AssetAlreadyExistsError):
            repo.save(_asset(conn, branch, "ACT-3", serial_number="SN-9"))
        # Sin número de serie no aplica la unicidad.
        repo.save(_asset(conn, branch, "ACT-4"))
        repo.save(_asset(conn, branch, "ACT-5"))

    def test_update_persists_and_checks_version(self, conn):
        branch = _branch(conn)
        repo = SqliteAssetRepository(conn)
        asset = _asset(conn, branch)
        repo.save(asset)

        mine_repo, theirs_repo = SqliteAssetRepository(conn), SqliteAssetRepository(conn)
        mine = mine_repo.get(asset.id)
        theirs = theirs_repo.get(asset.id)
        mine.commission()
        mine_repo.update(mine)
        stored = repo.get(asset.id)
        assert stored.status is AssetStatus.AVAILABLE and stored.version == 2

        theirs.change_condition(AssetCondition.FAIR)
        with pytest.raises(AssetConcurrencyError):
            theirs_repo.update(theirs)
        assert repo.get(asset.id).condition is AssetCondition.NEW

    def test_same_repo_tracks_loaded_version(self, conn):
        branch = _branch(conn)
        repo = SqliteAssetRepository(conn)
        asset = _asset(conn, branch)
        repo.save(asset)
        loaded = repo.get(asset.id)
        loaded.commission()
        loaded.change_condition(AssetCondition.GOOD)
        repo.update(loaded)
        loaded.suspend("x")
        repo.update(loaded)
        assert repo.get(asset.id).version == 4


# ── etiquetas ────────────────────────────────────────────────────────────────
class TestTagRepository:
    def test_roundtrip_and_uniques(self, conn):
        branch = _branch(conn)
        asset = _asset(conn, branch)
        SqliteAssetRepository(conn).save(asset)
        repo = SqliteAssetTagRepository(conn)
        tag = AssetTag.create(asset.id, "TAG-0001", new_uuid())
        repo.save(tag)
        assert repo.get(tag.id) == tag
        assert repo.get_by_qr_token(tag.qr_public_token).id == tag.id
        assert repo.get_by_tag_number("TAG-0001").id == tag.id
        tag.mark_printed()
        tag.activate()
        repo.update(tag)
        assert repo.get(tag.id).status is AssetTagStatus.ACTIVE
        assert [t.id for t in repo.list_active_for_asset(asset.id)] == [tag.id]
        with pytest.raises(AssetTagDuplicateError):
            repo.save(AssetTag.create(asset.id, "TAG-0001", new_uuid()))
        dup = AssetTag.create(asset.id, "TAG-0002", tag.operation_id)
        with pytest.raises(DuplicateOperationError):
            repo.save(dup)


# ── folio operativo por sucursal ─────────────────────────────────────────────
class TestAssetNumber:
    def test_default_format_uses_branch_code(self, conn):
        branch = _branch(conn, "QRO")
        gen = AssetNumberGenerator(conn)
        assert gen.next_number(branch) == "ACT-QRO-000001"
        assert gen.next_number(branch) == "ACT-QRO-000002"

    def test_branch_without_code_uses_prefix_only(self, conn):
        branch = _branch(conn)
        assert AssetNumberGenerator(conn).next_number(branch) == "ACT-000001"

    def test_branch_settings_change_format(self, conn):
        branch = _branch(conn, "SBP")
        other = _branch(conn, "QRO")
        manager = new_uuid()
        SqliteAssetNumberSettingsRepository(conn).save(
            branch, AssetNumberFormat(prefix="EQ", digits=4, include_branch_code=False),
            updated_by_user_id=manager)
        gen = AssetNumberGenerator(conn)
        assert gen.next_number(branch) == "EQ-0001"
        assert gen.next_number(other) == "ACT-QRO-000001"
        stored = SqliteAssetNumberSettingsRepository(conn).get(branch)
        assert stored == AssetNumberFormat(prefix="EQ", digits=4, include_branch_code=False)
        assert conn.execute("SELECT updated_by_user_id FROM asset_number_settings"
                            " WHERE branch_id=?", (branch,)).fetchone()[0] == manager

    def test_prefix_shared_with_another_document_keeps_its_own_counter(self, conn):
        from backend.infrastructure.db.repositories.document_output.branch_document_folio import (
            next_branch_folio,
        )

        branch = _branch(conn, "LEO")
        assert next_branch_folio(conn, "V", branch) == "V-LEO-000001"   # una venta
        SqliteAssetNumberSettingsRepository(conn).save(
            branch, AssetNumberFormat(prefix="V"), updated_by_user_id=new_uuid())
        assert AssetNumberGenerator(conn).next_number(branch) == "V-LEO-000001"
        # El consecutivo de ventas no se movió por el alta del activo.
        assert next_branch_folio(conn, "V", branch) == "V-LEO-000002"

    def test_generated_number_is_saved(self, conn):
        branch = _branch(conn, "MTY")
        number = AssetNumberGenerator(conn).next_number(branch)
        asset = _asset(conn, branch, number)
        SqliteAssetRepository(conn).save(asset)
        assert SqliteAssetRepository(conn).get_by_asset_number("ACT-MTY-000001").id == asset.id


# ── unidad de trabajo ────────────────────────────────────────────────────────
class TestUnitOfWork:
    def test_commit_and_rollback(self, conn):
        branch = _branch(conn, "GDL")
        conn.commit()
        with AssetsUnitOfWork(conn) as uow:
            number = uow.asset_numbers.next_number(branch)
            asset = _asset(conn, branch, number)
            uow.assets.save(asset)
        assert SqliteAssetRepository(conn).get(asset.id) is not None

        with pytest.raises(RuntimeError):
            with AssetsUnitOfWork(conn) as uow:
                number = uow.asset_numbers.next_number(branch)
                failed = _asset(conn, branch, number)
                uow.assets.save(failed)
                raise RuntimeError("falla a media operación")
        assert SqliteAssetRepository(conn).get(failed.id) is None
        # El consecutivo tampoco avanzó: el siguiente vuelve a ser el 2.
        assert AssetNumberGenerator(conn).next_number(branch) == "ACT-GDL-000002"
