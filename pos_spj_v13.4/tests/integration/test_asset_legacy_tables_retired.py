"""SDLC-ASSET-004 — las seis tablas legacy de activos dejan de existir en bases
nuevas, y en una base existente sólo se retiran si están vacías.

Decisión del responsable (2026-11-02): si hay filas, van «al EAM nuevo cuando
exista» (SDLC-ASSET-010), así que una tabla con datos se conserva intacta.
"""

from __future__ import annotations

import importlib
import sqlite3

import pytest

LEGACY = ("activos", "mantenimientos", "assets", "asset_maintenance",
          "activos_depreciacion", "depreciacion_acumulada")


def _tables(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


@pytest.fixture(scope="module")
def born_clean():
    import migrations.m000_base_schema as base
    from migrations import engine

    conn = sqlite3.connect(":memory:")
    base.up(conn)
    conn.commit()
    engine.up(conn)
    conn.commit()
    yield conn
    conn.close()


def test_new_database_has_no_legacy_asset_tables(born_clean):
    present = _tables(born_clean) & set(LEGACY)
    assert not present, f"tablas legacy de activos en una base nueva: {sorted(present)}"


def test_new_database_keeps_fixed_assets(born_clean):
    assert "fixed_assets" in _tables(born_clean)


def test_retirement_is_registered_in_engine():
    from migrations import engine

    assert ("414", "migrations.standalone.414_retire_legacy_asset_tables") in [
        (m.version, m.module) for m in engine.MIGRATIONS]


def _legacy_db():
    import migrations.m000_base_schema as base

    conn = sqlite3.connect(":memory:")
    base._create_activos(conn)
    conn.execute("CREATE TABLE activos_depreciacion (id TEXT PRIMARY KEY, activo_id TEXT, monto REAL)")
    importlib.import_module("migrations.standalone.060_depreciacion_acumulada").run(conn)
    return conn


def test_existing_rows_are_kept_for_the_eam_and_empty_tables_are_dropped():
    conn = _legacy_db()
    conn.execute("INSERT INTO activos (id, nombre, valor_adquisicion) VALUES ('a1', 'Báscula', 1500.5)")
    conn.execute("INSERT INTO mantenimientos (id, activo_id, costo) VALUES ('m1', 'a1', 200)")
    conn.commit()

    retire = importlib.import_module("migrations.standalone.414_retire_legacy_asset_tables")
    retire.run(conn)
    retire.run(conn)  # idempotente

    tables = _tables(conn)
    assert {"activos", "mantenimientos"} <= tables
    assert conn.execute("SELECT nombre, valor_adquisicion FROM activos").fetchall() == [("Báscula", 1500.5)]
    assert conn.execute("SELECT activo_id FROM mantenimientos").fetchall() == [("a1",)]
    dropped = {"assets", "asset_maintenance", "activos_depreciacion", "depreciacion_acumulada"}
    assert not (tables & dropped), sorted(tables & dropped)
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert not {"idx_da_activo", "idx_da_periodo"} & indexes
