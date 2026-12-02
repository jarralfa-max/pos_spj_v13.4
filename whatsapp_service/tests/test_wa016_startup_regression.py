"""SDLC-WA-016 — regresión del arranque, fijada ANTES de rearmarlo.

Lo que ve quien opera el canal no debe moverse al pasar de `main.py` a la
fábrica: mismas rutas, mismo `/health` y `/`, misma firma de webhooks, mismo
gate de producción (antes de abrir la base) y el lanzador sigue levantando
`whatsapp_service.main:app`. Todo se ejercita sobre la app real, con su
lifespan, contra bases aisladas.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import sys
import time

import pytest
from fastapi.testclient import TestClient

# Método + ruta de `main:app` antes del cambio (incluye las legacy, D1).
EXPECTED_ROUTES = {
    ("GET", "/openapi.json"), ("HEAD", "/openapi.json"),
    ("GET", "/docs"), ("HEAD", "/docs"),
    ("GET", "/docs/oauth2-redirect"), ("HEAD", "/docs/oauth2-redirect"),
    ("GET", "/redoc"), ("HEAD", "/redoc"),
    ("GET", "/webhook"),
    ("POST", "/webhook"),
    ("POST", "/webhook/mercadopago"),
    ("POST", "/api/notify/pedido-listo"),
    ("POST", "/api/notify/anticipo"),
    ("POST", "/api/notify/cotizacion"),
    ("POST", "/api/notify/send"),
    ("POST", "/api/notify/v2/pedido-listo"),
    ("POST", "/api/notify/v2/anticipo"),
    ("POST", "/api/notify/v2/cotizacion"),
    ("POST", "/api/notify/v2/send"),
    ("GET", "/api/delivery/orders/pending"),
    ("POST", "/api/delivery/orders/status"),
    ("GET", "/diagnostics"),
    ("GET", "/health"),
    ("GET", "/"),
}

ROOT_BODY = {"service": "SPJ POS WhatsApp Service", "version": "1.0.0", "docs": "/docs"}
SECRET_GETTERS = ("get_meta_access_token", "get_meta_phone_number_id", "get_verify_token",
                  "get_app_secret", "get_internal_api_key")


def _route_set(app):
    return {(method, route.path) for route in app.routes
            for method in (getattr(route, "methods", None) or ())}


def _fresh_app():
    """Una app sin estado previo de otra prueba."""
    try:
        from whatsapp_service.bootstrap.application_factory import create_app
    except ImportError:  # antes de WA-016 la app sólo existía en main.py
        import importlib
        import whatsapp_service.main as main
        return importlib.reload(main).app
    return create_app()


@pytest.fixture
def channel_env(tmp_path, monkeypatch):
    """Base del ERP con el esquema del canal (lo crea el motor del ERP, 442)."""
    from migrations.whatsapp_runtime import migrate_channel_schema
    from whatsapp_service.config import settings

    db = tmp_path / "erp.db"
    conn = sqlite3.connect(db)
    migrate_channel_schema(conn)
    conn.close()
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("WA_ALLOW_UNSIGNED_WEBHOOKS", raising=False)
    monkeypatch.delenv("WA_INTEGRATION_INSTANCE_ID", raising=False)
    monkeypatch.setattr(settings, "ERP_DB_PATH", str(db))
    monkeypatch.setattr(settings, "CONTEXT_DB_PATH", str(tmp_path / "conversations.db"))
    for key in ("WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID", "WA_APP_SECRET",
                "WA_INTERNAL_API_KEY", "MP_ACCESS_TOKEN"):
        monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "WA_VERIFY_TOKEN", "test-verification")
    return db


# ── Rutas ────────────────────────────────────────────────────────────────────

def test_main_app_exposes_exactly_the_same_routes():
    from whatsapp_service.main import app
    assert _route_set(app) == EXPECTED_ROUTES


# ── /health y / ──────────────────────────────────────────────────────────────

def test_health_and_root_without_runtime():
    client = TestClient(_fresh_app())  # sin `with`: no corre el lifespan
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "UNKNOWN", "service": "whatsapp-service",
                             "erp_connected": False, "checks": []}
    root = client.get("/")
    assert root.status_code == 200
    assert root.json() == ROOT_BODY


def test_health_and_root_with_migrated_database(channel_env):
    with TestClient(_fresh_app()) as client:
        health = client.get("/health")
        root = client.get("/")
    assert health.status_code == 200
    body = health.json()
    assert body["service"] == "whatsapp-service"
    assert body["erp_connected"] is True
    assert body["status"] in ("HEALTHY", "DEGRADED", "UNHEALTHY", "UNKNOWN")
    names = {c["name"]: c["status"] for c in body["checks"]}
    assert names["database"] == "HEALTHY"
    assert root.json() == ROOT_BODY


# ── Arranque ─────────────────────────────────────────────────────────────────

@pytest.fixture
def bridge_spy(monkeypatch):
    from whatsapp_service.erp import bridge as bridge_module

    real = bridge_module.ERPBridge
    created = []

    class _Spy(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(bridge_module, "ERPBridge", _Spy)
    return created


def test_database_without_channel_schema_fails_without_ddl_and_closes_bridge(
        channel_env, bridge_spy, monkeypatch, tmp_path):
    from whatsapp_service.config import settings
    empty = tmp_path / "vacia.db"
    sqlite3.connect(empty).close()
    monkeypatch.setattr(settings, "ERP_DB_PATH", str(empty))

    with pytest.raises(RuntimeError, match="not migrated"):
        with TestClient(_fresh_app()):
            pass

    conn = sqlite3.connect(empty)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
    conn.close()
    assert len(bridge_spy) == 1
    assert bridge_spy[0]._conn is None


def test_production_gate_aborts_before_opening_the_bridge(channel_env, bridge_spy, monkeypatch):
    from whatsapp_service.config import settings
    monkeypatch.setattr(settings, "is_production", lambda: True)
    for name in SECRET_GETTERS:
        monkeypatch.setattr(settings, name, lambda: "")

    with pytest.raises(RuntimeError, match="producción"):
        with TestClient(_fresh_app()):
            pass
    assert bridge_spy == []


# ── Firma de webhooks sobre la app real ──────────────────────────────────────

def _meta_signature(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_meta_webhook_signature_contract(channel_env, monkeypatch):
    from whatsapp_service.config import settings
    body = json.dumps({"entry": []}).encode()
    with TestClient(_fresh_app()) as client:
        monkeypatch.setattr(settings, "get_app_secret", lambda: "meta-secret")
        ok = client.post("/webhook", content=body, headers={
            "X-Hub-Signature-256": _meta_signature(body, "meta-secret"),
            "Content-Type": "application/json"})
        bad = client.post("/webhook", content=body, headers={
            "X-Hub-Signature-256": "sha256=deadbeef", "Content-Type": "application/json"})
        missing = client.post("/webhook", content=body,
                              headers={"Content-Type": "application/json"})
        monkeypatch.setattr(settings, "get_app_secret", lambda: "")
        unsigned = client.post("/webhook", content=body,
                               headers={"Content-Type": "application/json"})
    assert ok.status_code == 200 and ok.json() == {"status": "ok"}
    assert bad.status_code == 403
    assert missing.status_code == 403
    assert unsigned.status_code == 503


def test_meta_webhook_verification_contract(channel_env):
    with TestClient(_fresh_app()) as client:
        good = client.get("/webhook", params={"hub.mode": "subscribe",
                                              "hub.verify_token": "test-verification",
                                              "hub.challenge": "reto"})
        bad = client.get("/webhook", params={"hub.mode": "subscribe",
                                             "hub.verify_token": "otro",
                                             "hub.challenge": "reto"})
    assert good.status_code == 200 and good.text == "reto"
    assert bad.status_code == 403


def _mp_headers(data_id: str, secret: str, request_id: str = "req-1") -> dict:
    ts = str(int(time.time()))
    manifest = f"id:{data_id.lower()};request-id:{request_id};ts:{ts};"
    v1 = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return {"x-signature": f"ts={ts},v1={v1}", "x-request-id": request_id}


def test_mercadopago_webhook_signature_contract(channel_env, monkeypatch):
    from whatsapp_service.config import settings
    body = {"action": "test.created", "data": {"id": "123"}}
    with TestClient(_fresh_app()) as client:
        monkeypatch.setattr(settings, "get_mp_webhook_secret", lambda: "mp-secret")
        ok = client.post("/webhook/mercadopago?data.id=123", json=body,
                         headers=_mp_headers("123", "mp-secret"))
        bad = client.post("/webhook/mercadopago?data.id=123", json=body,
                          headers=_mp_headers("123", "otro-secreto"))
        monkeypatch.setattr(settings, "get_mp_webhook_secret", lambda: "")
        unsigned = client.post("/webhook/mercadopago?data.id=123", json=body)
    assert ok.status_code == 200 and ok.json() == {"status": "ok"}
    assert bad.status_code == 403
    assert unsigned.status_code == 503


# ── Lanzador ─────────────────────────────────────────────────────────────────

def test_service_host_serves_main_app():
    from whatsapp_service import service_host
    import whatsapp_service.main as main

    before = list(sys.path)
    try:
        server = service_host.build_server()
    finally:
        sys.path[:] = before
    assert server.config.app is main.app
    assert server.config.workers == 1
    assert server.config.reload is False
