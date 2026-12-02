"""SDLC-ASSET-012 — Activos abre con datos: composición real del shell sobre SQLite.

Sin presentador falso: ``create_assets_view`` (la fábrica que registra el shell)
sobre la cadena completa de migraciones, un administrador real y un activo
guardado con los repositorios de SDLC-ASSET-010.
"""

from __future__ import annotations

import os
import sqlite3

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)

from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.entities.asset_location import AssetLocation
from backend.domain.assets.entities.asset_tag import AssetTag
from backend.domain.assets.enums import AssetLocationType
from backend.infrastructure.db.repositories.assets import (
    AssetNumberGenerator,
    SqliteAssetCategoryRepository,
    SqliteAssetLocationRepository,
    SqliteAssetRepository,
    SqliteAssetTagRepository,
)
from backend.shared.ids import new_uuid
from frontend.desktop.modules.assets.shell_registration import create_assets_view


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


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
    yield mem
    mem.close()


class _Session:
    def __init__(self, user_id: str, branch_id: str) -> None:
        self.user_id = user_id
        self.sucursal_id = branch_id

    def tiene_permiso(self, _permission: str) -> bool:
        return True


def _seed(conn):
    branch = new_uuid()
    conn.execute("INSERT INTO sucursales (id, nombre, activa) VALUES (?, 'Querétaro', 1)",
                 (branch,))
    conn.execute("INSERT INTO branch_profiles (id, branch_id, code, name, created_at,"
                 " updated_at) VALUES (?,?,?,?,'x','x')", (new_uuid(), branch, "QRO", "Querétaro"))
    admin = new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES (?,?,?,?,?,?,1)",
                 (admin, "Ana Admin", f"admin-{admin[-6:]}", "x", "admin", branch))
    custodian = new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES (?,?,?,?,?,?,1)",
                 (custodian, "Carlos Custodio", f"cust-{custodian[-6:]}", "x", "cajero", branch))

    category = SqliteAssetCategoryRepository(conn).get_by_code("BASCULAS")
    locations = SqliteAssetLocationRepository(conn)
    suc = AssetLocation.create(branch, "SUC", "Sucursal", AssetLocationType.BRANCH)
    area = AssetLocation.create(branch, "PISO", "Piso de venta", AssetLocationType.AREA,
                                parent_location_id=suc.id)
    locations.save(suc)
    locations.save(area)
    number = AssetNumberGenerator(conn).next_number(branch)
    asset = Asset.create(number, "Báscula de piso", category.id, new_uuid(),
                         created_by_user_id=admin, origin_branch_id=branch,
                         serial_number="SN-777", manufacturer="Torrey", model="EQB",
                         custodian_user_id=custodian, current_location_id=area.id)
    asset.commission()
    SqliteAssetRepository(conn).save(asset)
    tag = AssetTag.create(asset.id, "TAG-0001", new_uuid())
    tag.mark_printed()
    tag.activate()
    SqliteAssetTagRepository(conn).save(tag)
    conn.commit()
    return admin, branch, asset


def _directory_page(workspace):
    from frontend.desktop.modules.assets.pages.assets_directory_page import AssetsDirectoryPage

    workspace.select_route("assets.directory")
    return workspace.findChild(AssetsDirectoryPage)


def test_shell_composition_injects_query_services(app, conn):
    admin, branch, asset = _seed(conn)
    workspace = create_assets_view(conn, _Session(admin, branch))
    presenter = workspace._presenter
    for key in ("dashboard", "directory", "detail"):
        assert presenter.query_service(key) is not None, key
    assert presenter.dashboard().total_assets == 1
    assert presenter.dashboard().available == 1


def test_directory_shows_section_93_columns_with_data(app, conn):
    admin, branch, asset = _seed(conn)
    workspace = create_assets_view(conn, _Session(admin, branch))
    page = _directory_page(workspace)
    page.reload()
    assert page._stack.currentWidget() is page._table
    table = page._table
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    row = {headers[c]: table.item(0, c).text() for c in range(table.columnCount())}
    assert row["Folio"] == "ACT-QRO-000001"
    assert row["Etiqueta"] == "TAG-0001"
    assert row["Activo"] == "Báscula de piso"
    assert row["Categoría"] == "Básculas"
    assert row["Serie"] == "SN-777"
    assert row["Sucursal"] == "Querétaro"
    assert row["Ubicación"] == "Piso de venta"
    assert row["Custodio"] == "Carlos Custodio"
    assert row["Condición"]
    assert row["Estado"] == "Disponible"


def test_directory_filters(app, conn):
    admin, branch, asset = _seed(conn)
    presenter = create_assets_view(conn, _Session(admin, branch))._presenter
    assert [a.id for a in presenter.directory(search="sn-777")] == [asset.id]
    assert [a.id for a in presenter.directory(search="tag-0001")] == [asset.id]
    assert presenter.directory(search="no existe") == []
    category_id = asset.asset_category_id
    assert [a.id for a in presenter.directory(category_id=category_id)] == [asset.id]
    assert presenter.directory(category_id=new_uuid()) == []
    assert [a.id for a in presenter.directory(location_id=asset.current_location_id)] == [asset.id]
    assert [a.id for a in presenter.directory(custodian_user_id=asset.custodian_user_id)] == [asset.id]
    assert presenter.directory(condition="POOR") == []
    assert [a.id for a in presenter.directory(criticality="MEDIUM")] == [asset.id]
    assert [a.id for a in presenter.directory(warranty_status="NONE")] == [asset.id]
    assert [a.id for a in presenter.directory(branch_id="*")] == [asset.id]
    options = presenter.directory_options()
    assert ("Básculas" in dict(options["categories"]).values())
    assert dict(options["branches"]) == {branch: "Querétaro"}
    assert dict(options["custodians"]) == {asset.custodian_user_id: "Carlos Custodio"}


def test_detail_has_tabs_with_route_ids(app, conn):
    admin, branch, asset = _seed(conn)
    workspace = create_assets_view(conn, _Session(admin, branch))
    workspace.select_route("assets.directory")
    workspace._open_asset_detail(asset.id)
    page = workspace._detail_page
    assert not page._card.isHidden()
    assert page.tab_route_ids() == ("assets.detail.summary", "assets.detail.information",
                                    "assets.detail.location", "assets.detail.custody")
    assert page._labels["asset_number"].text() == "ACT-QRO-000001"
    assert page._labels["branch_name"].text() == "Querétaro"
    assert page._labels["custodian_name"].text() == "Carlos Custodio"
    assert page._labels["tag_number"].text() == "TAG-0001"
    page.select_tab("assets.detail.custody")
    assert page.current_tab_route_id() == "assets.detail.custody"
