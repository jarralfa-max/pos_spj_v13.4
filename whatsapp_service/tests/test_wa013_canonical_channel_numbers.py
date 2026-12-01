"""SDLC-WA-013 (decisión del responsable 2026-11-20) — `whatsapp_channel_numbers`
es el registro de números del camino vivo.

- El webhook resuelve el número que recibió el mensaje desde la tabla canónica
  (sucursal y rol), no desde `whatsapp_numeros`.
- La respuesta sale por el número que recibió el mensaje; un aviso con
  sucursal sale por el número de esa sucursal; el token es el de su cuenta.
- Sin números dados de alta (hasta SDLC-WA-043) no revienta: lo dice el log y
  el estado de salud.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from pathlib import Path

import pytest

from backend.infrastructure.db.schema.whatsapp_schema import create_whatsapp_schema
from backend.shared.ids import new_uuid
from whatsapp_service.config.numbers import NumberRegistry, NumeroTipo

_SERVICE = Path(__file__).resolve().parents[1]
_BRANCH = "019a0000-0000-7000-8000-00000000b001"
_NOW = "2026-11-20T00:00:00+00:00"


def _conn():
    conn = sqlite3.connect(":memory:")
    create_whatsapp_schema(conn)
    conn.execute("CREATE TABLE sucursales (id TEXT PRIMARY KEY, nombre TEXT)")
    conn.execute("INSERT INTO sucursales VALUES (?, 'Centro')", (_BRANCH,))
    return conn


def _account(conn, secret_ref=None):
    account_id = new_uuid()
    conn.execute(
        "INSERT INTO whatsapp_business_accounts (id, provider, business_account_external_id,"
        " display_name, status, secret_reference_id, created_at, updated_at)"
        " VALUES (?, 'META', ?, 'SPJ', 'ACTIVE', ?, ?, ?)",
        (account_id, new_uuid(), secret_ref, _NOW, _NOW))
    return account_id


def _number(conn, account_id, external_id, role, branch_id=None, status="ACTIVE"):
    conn.execute(
        "INSERT INTO whatsapp_channel_numbers (id, account_id, phone_number_external_id,"
        " display_phone_number, normalized_phone_number, branch_id, channel_role, status,"
        " timezone, locale, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,'America/Mexico_City','es-MX',?,?)",
        (new_uuid(), account_id, external_id, "+525500000000", "+525500000000",
         branch_id, role, status, _NOW, _NOW))


def test_live_registry_reads_the_canonical_table():
    conn = _conn()
    account = _account(conn)
    _number(conn, account, "pn-centro", "BRANCH_SALES", _BRANCH)
    _number(conn, account, "pn-global", "GLOBAL_CUSTOMER_SERVICE")
    _number(conn, account, "pn-retirado", "BRANCH_SALES", _BRANCH, status="RETIRED")

    registry = NumberRegistry(conn)

    centro = registry.get("pn-centro")
    assert centro.tipo == NumeroTipo.VENTAS
    assert centro.sucursal_id == _BRANCH and centro.sucursal_nombre == "Centro"
    assert registry.get("pn-global").tipo == NumeroTipo.GLOBAL
    assert registry.get("pn-global").sucursal_id is None
    assert registry.get("pn-retirado") is None
    assert registry.get_for_sucursal(_BRANCH).phone_number_id == "pn-centro"


def test_legacy_whatsapp_numeros_is_not_a_source():
    source = (_SERVICE / "config" / "numbers.py").read_text(encoding="utf-8")
    assert "whatsapp_numeros" not in source


def test_empty_registry_is_reported_and_does_not_crash(caplog):
    conn = _conn()
    with caplog.at_level(logging.WARNING, logger="wa.numbers"):
        registry = NumberRegistry(conn)
    assert registry.is_empty
    assert any("whatsapp_channel_numbers" in r.getMessage() for r in caplog.records)

    from whatsapp_service.bootstrap.health_checks import HealthStatus, check_channel_numbers

    root = type("R", (), {"registry": type("G", (), {"get": staticmethod(lambda _n: conn)})()})()
    result = check_channel_numbers(root)
    assert result.status == HealthStatus.DEGRADED
    assert "SDLC-WA-043" in result.detail


def test_missing_canonical_table_does_not_crash(caplog):
    with caplog.at_level(logging.ERROR, logger="wa.numbers"):
        registry = NumberRegistry(sqlite3.connect(":memory:"))
    assert registry.is_empty


def test_reply_goes_out_by_the_receiving_number_and_its_account_token(monkeypatch):
    from whatsapp_service.messaging import sender

    conn = _conn()
    account = _account(conn, secret_ref="wa-cuenta-centro")
    _number(conn, account, "pn-centro", "BRANCH_SALES", _BRANCH)
    _number(conn, _account(conn), "pn-global", "GLOBAL_CUSTOMER_SERVICE")
    registry = NumberRegistry(conn)
    monkeypatch.setattr(sender, "get_meta_access_token", lambda: "token-integracion")
    monkeypatch.setattr(sender, "get_meta_phone_number_id", lambda: "pn-integracion")
    monkeypatch.setattr(sender, "_account_token", lambda ref: {"wa-cuenta-centro": "token-centro"}.get(ref, ""))
    sender.set_number_registry(registry)
    try:
        with sender.replying_from("pn-centro"):
            assert sender._get_whatsapp_config() == ("token-centro", "pn-centro")
        assert sender._get_whatsapp_config(_BRANCH) == ("token-centro", "pn-centro")
        with sender.replying_from("pn-global"):
            assert sender._get_whatsapp_config() == ("token-integracion", "pn-global")
        assert sender._get_whatsapp_config() == ("token-integracion", "pn-integracion")
    finally:
        sender.set_number_registry(None)


def test_router_replies_from_the_receiving_number():
    source = (_SERVICE / "router" / "message_router.py").read_text(encoding="utf-8")
    assert "replying_from(" in source
