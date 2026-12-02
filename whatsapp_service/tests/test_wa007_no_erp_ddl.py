"""SDLC-WA-007: el microservicio no ejecuta DDL ni migraciones sobre la base del
ERP, no escribe `configuraciones` del ERP y sus ids son UUIDv7.

El esquema del canal lo crea el motor de migraciones del ERP (migración 442); al
arrancar el canal sólo VALIDA que exista.
"""
from __future__ import annotations

import asyncio
import importlib
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

_SERVICE = Path(__file__).resolve().parents[1]
_DDL = re.compile(r"\b(CREATE\s+(UNIQUE\s+)?(TABLE|INDEX)|ALTER\s+TABLE|DROP\s+TABLE)\b", re.I)


def _codigo():
    for path in _SERVICE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        yield path, path.read_text(encoding="utf-8")


def test_no_ddl_in_the_microservice():
    culpables = [str(p.relative_to(_SERVICE)) for p, src in _codigo() if _DDL.search(src)]
    assert culpables == []


def test_no_uuid4_and_no_configuraciones_writes():
    culpables = [str(p.relative_to(_SERVICE)) for p, src in _codigo()
                 if "uuid4(" in src or re.search(r"INSERT\s+INTO\s+configuraciones", src, re.I)]
    assert culpables == []


def test_startup_validates_instead_of_migrating():
    main = (_SERVICE / "bootstrap" / "lifecycle.py").read_text(encoding="utf-8")
    assert "migrate_channel_schema" not in main
    assert "validate_channel_schema" in main


def test_validation_does_not_create_tables(tmp_path):
    from migrations.whatsapp_runtime import validate_channel_schema
    db = tmp_path / "erp.db"
    conn = sqlite3.connect(db)
    with pytest.raises(RuntimeError, match="migr"):
        validate_channel_schema(conn)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
    importlib.import_module("migrations.standalone.442_whatsapp_channel_runtime_schema").run(conn)
    validate_channel_schema(conn)
    conn.close()


def test_intent_resolver_keeps_last_error_in_memory_not_in_erp_config():
    from whatsapp_service.ai.intent_resolver import IntentResolver

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TEMP TABLE configuraciones (clave TEXT PRIMARY KEY, valor TEXT)")

    class _Parser:
        async def parse(self, msg):
            return SimpleNamespace(intent="saludo", products=[], source="", confidence=1)

    resolver = IntentResolver.__new__(IntentResolver)
    resolver.db, resolver.parser, resolver.audit = db, _Parser(), None
    resolver._enrich_products = lambda parsed, msg: parsed
    asyncio.run(resolver.resolve(SimpleNamespace(text="hola", from_number="+52"), None))
    assert db.execute("SELECT COUNT(*) FROM configuraciones").fetchone()[0] == 0
    assert resolver.last_error == "IA desactivada"
