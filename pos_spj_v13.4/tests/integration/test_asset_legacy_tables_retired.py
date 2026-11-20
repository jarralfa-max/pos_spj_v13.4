"""SDLC-ASSET-004 — las seis tablas legacy de activos se retiran de toda base.

Decisión del responsable (2026-11-20): «Sí, elimina todo lo que sea legacy». La
414 las borra en bases existentes y, si alguna tuviera filas, falla con un
mensaje claro en vez de conservarla en silencio. m000 y la 060 ya no las crean.
"""

from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path

import pytest

LEGACY = ("activos", "mantenimientos", "assets", "asset_maintenance",
          "activos_depreciacion", "depreciacion_acumulada")
REPO = Path(__file__).resolve().parents[2]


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


def test_base_schema_no_longer_creates_them():
    import migrations.m000_base_schema as base

    conn = sqlite3.connect(":memory:")
    base.up(conn)
    assert not (_tables(conn) & set(LEGACY))
    assert not hasattr(base, "_create_activos")


def test_migration_060_is_gone():
    from migrations import engine

    assert "060" not in {m.version for m in engine.MIGRATIONS}
    assert not (REPO / "migrations" / "standalone" / "060_depreciacion_acumulada.py").exists()


def test_retirement_is_registered_in_engine():
    from migrations import engine

    assert ("414", "migrations.standalone.414_retire_legacy_asset_tables") in [
        (m.version, m.module) for m in engine.MIGRATIONS]


def _legacy_db():
    conn = sqlite3.connect(":memory:")
    for table in LEGACY:
        conn.execute(f'CREATE TABLE "{table}" (id TEXT PRIMARY KEY, activo_id TEXT, monto REAL)')
    conn.execute("CREATE INDEX idx_da_activo ON depreciacion_acumulada(activo_id)")
    return conn


def test_existing_empty_tables_are_all_dropped():
    conn = _legacy_db()
    retire = importlib.import_module("migrations.standalone.414_retire_legacy_asset_tables")
    retire.run(conn)
    retire.run(conn)  # idempotente
    assert not (_tables(conn) & set(LEGACY))
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_da_activo" not in indexes


def test_rows_in_a_legacy_table_fail_loudly_and_drop_nothing():
    conn = _legacy_db()
    conn.execute("INSERT INTO mantenimientos (id, activo_id, monto) VALUES ('m1', 'a1', 200)")
    conn.commit()
    retire = importlib.import_module("migrations.standalone.414_retire_legacy_asset_tables")
    with pytest.raises(RuntimeError, match="mantenimientos.*1"):
        retire.run(conn)
    assert set(LEGACY) <= _tables(conn)
