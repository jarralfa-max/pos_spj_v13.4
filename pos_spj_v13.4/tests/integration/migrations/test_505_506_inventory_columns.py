"""Migraciones 505/506 (SDLC-CORE-004): antes eran 172/173 y el motor nunca las
corría, así que una base creada antes de que `inventory_schema.py` declarara
`unit_id`/`location_type` se quedaba sin esas columnas.

Se prueban sobre bases temporales, nunca sobre un `.db` real.
"""
from __future__ import annotations

import importlib
import sqlite3

from migrations.engine import MIGRATIONS


def _columnas(conn, tabla):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")}


def _base_vieja(tmp_path):
    conn = sqlite3.connect(tmp_path / "estacion.db")
    conn.executescript("""
        CREATE TABLE inventory_ledger_lines (id TEXT PRIMARY KEY, movement_id TEXT,
            product_id TEXT, quantity TEXT, unit TEXT);
        CREATE TABLE storage_locations (id TEXT PRIMARY KEY, warehouse_id TEXT,
            code TEXT, name TEXT);
        INSERT INTO inventory_ledger_lines VALUES ('l1','m1','p1','2','KG');
        INSERT INTO storage_locations VALUES ('s1','w1','A1','Anaquel');
    """)
    return conn


def test_estan_registradas_en_el_motor():
    modulos = {m.version: m.module for m in MIGRATIONS}
    assert modulos["505"] == "migrations.standalone.505_inventory_ledger_line_unit_id"
    assert modulos["506"] == "migrations.standalone.506_storage_location_type"


def test_agregan_las_columnas_a_una_base_vieja_sin_tocar_datos(tmp_path):
    conn = _base_vieja(tmp_path)
    for modulo in ("505_inventory_ledger_line_unit_id", "506_storage_location_type"):
        mod = importlib.import_module(f"migrations.standalone.{modulo}")
        mod.run(conn)
        mod.run(conn)  # idempotente
    assert "unit_id" in _columnas(conn, "inventory_ledger_lines")
    assert "location_type" in _columnas(conn, "storage_locations")
    assert conn.execute("SELECT quantity, unit, unit_id FROM inventory_ledger_lines"
                        ).fetchone() == ("2", "KG", None)
    assert conn.execute("SELECT code, location_type FROM storage_locations"
                        ).fetchone() == ("A1", None)


def test_sin_las_tablas_no_hacen_nada(tmp_path):
    conn = sqlite3.connect(tmp_path / "vacia.db")
    for modulo in ("505_inventory_ledger_line_unit_id", "506_storage_location_type"):
        importlib.import_module(f"migrations.standalone.{modulo}").run(conn)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
