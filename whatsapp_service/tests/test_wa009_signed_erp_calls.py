"""SDLC-WA-009: las llamadas WhatsApp→ERP van firmadas, no con una X-API-Key fija.

Además la verificación ERP→WA guarda sus nonces en una tabla persistente: una
firma capturada no se puede repetir aunque el proceso se reinicie.
"""
from __future__ import annotations

import importlib
import sqlite3
import time

import httpx
import pytest

from backend.shared.security import service_signature as sig
from whatsapp_service.erp.bridge import ERPBridge

SECRET = "wa-channel-secret"
KID = "kid-1"


def _bridge_capturing(monkeypatch, tmp_path):
    vistos = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        return httpx.Response(200, json={"ok": True})

    bridge = ERPBridge(str(tmp_path / "erp.db"), api_url="http://erp.test", api_key=SECRET)
    monkeypatch.setattr("whatsapp_service.config.settings.get_erp_api_key_id", lambda: KID)
    bridge._transport = httpx.MockTransport(handler)
    return bridge, vistos


def test_bridge_no_longer_sends_static_api_key(monkeypatch, tmp_path):
    bridge, vistos = _bridge_capturing(monkeypatch, tmp_path)
    bridge._api_post("/api/v1/pedidos", {"a": 1})
    assert "x-api-key" not in {k.lower() for k in vistos[0].headers.keys()}


def test_bridge_request_is_hmac_signed_with_service_identity(monkeypatch, tmp_path):
    bridge, vistos = _bridge_capturing(monkeypatch, tmp_path)
    bridge._api_post("/api/v1/pedidos", {"a": 1})
    req = vistos[0]
    h = req.headers
    assert h[sig.H_SERVICE] == "whatsapp-channel"
    assert h[sig.H_KEY_ID] == KID
    assert h[sig.H_CORRELATION]
    esperado = sig.sign(SECRET, method="POST", path="/api/v1/pedidos",
                        service_id="whatsapp-channel", key_id=KID,
                        timestamp=h[sig.H_TIMESTAMP], nonce=h[sig.H_NONCE],
                        correlation_id=h[sig.H_CORRELATION], body=req.content)
    assert h[sig.H_SIGNATURE] == esperado


def test_each_request_gets_a_fresh_nonce(monkeypatch, tmp_path):
    bridge, vistos = _bridge_capturing(monkeypatch, tmp_path)
    bridge._api_get("/api/v1/clientes", q="5512345678")
    bridge._api_get("/api/v1/clientes", q="5512345678")
    assert vistos[0].headers[sig.H_NONCE] != vistos[1].headers[sig.H_NONCE]
    # la ruta firmada incluye la query
    assert "q=5512345678" in vistos[0].url.raw_path.decode()


def test_inbound_nonce_survives_process_restart(tmp_path, monkeypatch):
    """ERP→WA: un nonce aceptado sigue rechazado tras limpiar la memoria del proceso."""
    db = tmp_path / "erp.db"
    mig = importlib.import_module("migrations.standalone.440_service_identities")
    conn = sqlite3.connect(db)
    mig.run(conn)
    conn.close()
    monkeypatch.setattr("whatsapp_service.config.settings.ERP_DB_PATH", str(db))
    from whatsapp_service.middleware import service_auth
    service_auth.reset_nonce_cache()
    now = int(time.time())
    assert service_auth._is_replayed_nonce("n-1", now) is False
    service_auth.reset_nonce_cache()  # "reinicio": la memoria se pierde
    assert service_auth._is_replayed_nonce("n-1", now) is True
