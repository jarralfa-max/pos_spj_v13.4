"""SDLC-CRED-001 — migración 402: se retira la tabla legacy `cuentas_por_cobrar`.

Decisión del responsable 2026-11-16: «Sí, no contiene datos». Como seguro, la
migración se NIEGA si la tabla tiene filas (no las borra en silencio). Siempre
sobre bases SQLite en el directorio temporal de pytest, nunca sobre una real.
"""
from __future__ import annotations

import importlib
import sqlite3

import pytest

m402 = importlib.import_module("migrations.standalone.402_drop_cuentas_por_cobrar")

# DDL real de la tabla (migrations/m000_base_schema.py) + el índice de la 115.
_LEGACY = (
    """CREATE TABLE cuentas_por_cobrar (
        id TEXT PRIMARY KEY, cliente_id TEXT NOT NULL, venta_id TEXT, folio TEXT,
        monto_original REAL NOT NULL, saldo_pendiente REAL NOT NULL,
        estado TEXT DEFAULT 'pendiente', sucursal_id TEXT,
        fecha DATETIME DEFAULT (datetime('now')), fecha_pago DATETIME)""",
    "CREATE UNIQUE INDEX uq_cxc_venta_id ON cuentas_por_cobrar(venta_id)"
    " WHERE venta_id IS NOT NULL",
    # Una vista que la lee, como las que traen las bases reales.
    "CREATE VIEW v_cxc_abiertas AS SELECT * FROM cuentas_por_cobrar WHERE estado='pendiente'",
)


def _objects(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}


@pytest.fixture
def legacy_db(tmp_path):
    conn = sqlite3.connect(tmp_path / "pre_402.sqlite")
    for statement in _LEGACY:
        conn.execute(statement)
    conn.commit()
    yield conn
    conn.close()


def test_an_empty_table_is_dropped_with_its_index_and_views(legacy_db):
    m402.run(legacy_db)
    m402.run(legacy_db)                                  # idempotente

    assert not {"cuentas_por_cobrar", "uq_cxc_venta_id", "v_cxc_abiertas"} & _objects(legacy_db)
    assert legacy_db.execute("PRAGMA legacy_alter_table").fetchone()[0] == 0


def test_a_table_with_rows_is_left_untouched_and_the_migration_fails(legacy_db):
    legacy_db.execute("INSERT INTO cuentas_por_cobrar (id, cliente_id, monto_original,"
                      " saldo_pendiente) VALUES ('c1', 'cli', 100, 100)")
    legacy_db.commit()

    with pytest.raises(RuntimeError, match="1 fila"):
        m402.run(legacy_db)

    assert {"cuentas_por_cobrar", "uq_cxc_venta_id", "v_cxc_abiertas"} <= _objects(legacy_db)
    assert legacy_db.execute("SELECT COUNT(*) FROM cuentas_por_cobrar").fetchone()[0] == 1


def test_a_database_without_the_table_is_a_no_op(tmp_path):
    conn = sqlite3.connect(tmp_path / "nueva.sqlite")
    m402.run(conn)
    assert "cuentas_por_cobrar" not in _objects(conn)
    conn.close()
