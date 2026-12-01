"""SDLC-WA-013 — migración 411: se retira la tabla legacy `whatsapp_numeros`.

El registro vivo de números es `whatsapp_channel_numbers` y nadie lee ya la
tabla legacy, que guardaba `meta_token`/`twilio_token` en claro. El responsable
confirmó que no hay datos de WhatsApp (2026-11-20). Si aun así hubiera filas, la
migración se detiene con un mensaje y no borra nada.

Sólo bases en memoria o en el directorio temporal de la prueba.
"""
from __future__ import annotations

import importlib
import sqlite3

import pytest

_M411 = importlib.import_module("migrations.standalone.411_retire_whatsapp_numeros")


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _legacy(conn):
    conn.execute("""CREATE TABLE whatsapp_numeros (
        id TEXT NOT NULL PRIMARY KEY, sucursal_id TEXT, canal TEXT, meta_token TEXT,
        meta_phone_id TEXT, twilio_token TEXT)""")


def test_registered_in_the_engine():
    from migrations import engine

    assert ("411", "migrations.standalone.411_retire_whatsapp_numeros") in [
        (m.version, m.module) for m in engine.MIGRATIONS]


def test_empty_legacy_table_is_dropped_and_rerun_is_harmless():
    conn = sqlite3.connect(":memory:")
    _legacy(conn)
    _M411.run(conn)
    assert "whatsapp_numeros" not in _tables(conn)
    _M411.run(conn)


def test_rows_stop_the_migration_without_deleting_anything():
    conn = sqlite3.connect(":memory:")
    _legacy(conn)
    conn.execute("INSERT INTO whatsapp_numeros (id, meta_token) VALUES ('n-1', 'token-en-claro')")
    conn.commit()

    with pytest.raises(RuntimeError, match="whatsapp_numeros"):
        _M411.run(conn)

    assert conn.execute("SELECT COUNT(*) FROM whatsapp_numeros").fetchone()[0] == 1


def test_fresh_database_ends_without_the_legacy_table(tmp_path):
    import migrations.m000_base_schema as base
    from migrations import engine

    conn = sqlite3.connect(tmp_path / "nueva.sqlite")
    base.up(conn)
    conn.commit()
    engine.up(conn)
    assert "whatsapp_numeros" not in _tables(conn)
