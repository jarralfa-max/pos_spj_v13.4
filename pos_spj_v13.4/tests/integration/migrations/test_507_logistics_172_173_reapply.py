"""Migración 507 (SDLC-CORE-004, verificación 2026-12-08).

Una base migrada con la línea de Inventario del 2026-08-02 tiene "172"/"173"
marcadas por Inventario, así que el motor nunca le corre las 172/173 de
Logística. La 507 crea sus dos tablas si faltan y no toca nada si existen.
Bases temporales, nunca un `.db` real.
"""
from __future__ import annotations

import importlib
import sqlite3

from migrations.engine import MIGRATIONS

_TABLAS = ("logistics_loading_authorizations", "logistics_shipment_photos")


def _mig(nombre):
    return importlib.import_module(f"migrations.standalone.{nombre}")


def _esquema(conn):
    return sorted(conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master"))


def _logistica_minima(conn):
    conn.executescript("""
        CREATE TABLE logistics_shipments (id TEXT PRIMARY KEY);
        CREATE TABLE logistics_shipment_contents (id TEXT PRIMARY KEY);
    """)


def test_registrada_despues_de_505_506():
    versiones = [m.version for m in MIGRATIONS]
    modulos = {m.version: m.module for m in MIGRATIONS}
    assert modulos["507"] == "migrations.standalone.507_logistics_172_173_reapply"
    assert versiones.index("507") > versiones.index("506")


def test_crea_las_tablas_sombreadas_igual_que_172_173(tmp_path):
    sombreada = sqlite3.connect(tmp_path / "linea_inventario.db")
    _logistica_minima(sombreada)
    _mig("507_logistics_172_173_reapply").run(sombreada)
    _mig("507_logistics_172_173_reapply").run(sombreada)  # idempotente

    normal = sqlite3.connect(tmp_path / "historia_normal.db")
    _logistica_minima(normal)
    _mig("172_logistics_loading_authorizations").run(normal)
    _mig("173_logistics_shipment_photos").run(normal)

    columnas = lambda c, t: [tuple(r) for r in c.execute(f"PRAGMA table_info({t})")]
    fks = lambda c, t: [tuple(r) for r in c.execute(f"PRAGMA foreign_key_list({t})")]
    for tabla in _TABLAS:
        assert columnas(sombreada, tabla) == columnas(normal, tabla)
        assert fks(sombreada, tabla) == fks(normal, tabla)


def test_sobre_la_historia_normal_no_cambia_nada(tmp_path):
    conn = sqlite3.connect(tmp_path / "estacion.db")
    _logistica_minima(conn)
    _mig("172_logistics_loading_authorizations").run(conn)
    _mig("173_logistics_shipment_photos").run(conn)
    conn.execute("INSERT INTO logistics_shipments VALUES ('s1')")
    conn.execute("INSERT INTO logistics_loading_authorizations VALUES"
                 " ('a1','s1','l1','u1','motivo','op1','2026-08-01')")
    conn.commit()
    antes = _esquema(conn)
    for _ in range(2):
        _mig("507_logistics_172_173_reapply").run(conn)
        assert _esquema(conn) == antes
    assert conn.execute("SELECT COUNT(*) FROM logistics_loading_authorizations").fetchone() == (1,)
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
