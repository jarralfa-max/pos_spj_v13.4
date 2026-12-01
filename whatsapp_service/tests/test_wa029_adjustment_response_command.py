"""SDLC-WA-029: la respuesta del cliente a un ajuste de peso va a Orders como
comando (`/api/v1/pedidos/ajuste-peso/respuesta`); el canal ya no actualiza
`delivery_items`/`delivery_orders` legacy."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from types import SimpleNamespace

import httpx

from whatsapp_service.erp.bridge import ERPBridge
from whatsapp_service.router import message_router as mr


def _bridge(tmp_path, monkeypatch, status, body):
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(status, json=body)

    db = tmp_path / "erp.db"
    sqlite3.connect(db).close()
    monkeypatch.setattr("whatsapp_service.config.settings.get_erp_api_key_id", lambda: "kid")
    bridge = ERPBridge(str(db), api_url="http://erp.test", api_key="s3cret")
    bridge._transport = httpx.MockTransport(handler)
    return bridge, vistos


def test_bridge_sends_the_customer_decision_to_orders(tmp_path, monkeypatch):
    bridge, vistos = _bridge(tmp_path, monkeypatch, 200,
                             {"folio": "F-1", "resultado": "ACCEPTED", "total": "750.00"})
    r = bridge.responder_ajuste_peso("+525512345678", True)
    enviado = json.loads(vistos[0].content)
    assert vistos[0].url.path == "/api/v1/pedidos/ajuste-peso/respuesta"
    assert enviado["telefono"] == "+525512345678" and enviado["acepta"] is True
    assert enviado["operation_id"]
    assert r["resultado"] == "ACCEPTED"


def test_no_pending_adjustment_is_none(tmp_path, monkeypatch):
    bridge, _ = _bridge(tmp_path, monkeypatch, 404, {"detail": "NOT_FOUND"})
    assert bridge.responder_ajuste_peso("+525512345678", True) is None


def _router(resultado):
    router = mr.MessageRouter.__new__(mr.MessageRouter)
    llamadas = []

    def responder(tel, acepta):
        llamadas.append((tel, acepta))
        return resultado

    router.erp = SimpleNamespace(responder_ajuste_peso=responder,
                                 db=property(lambda _s: (_ for _ in ()).throw(AssertionError)))
    return router, llamadas


def test_router_uses_the_orders_command_and_reports_staff_pending(monkeypatch):
    enviados = []

    async def fake_send(to, text, *a, **k):
        enviados.append(text)

    monkeypatch.setattr(mr, "send_text", fake_send)
    router, llamadas = _router({"folio": "F-9", "resultado": "PENDING_STAFF_APPROVAL",
                                "total": "1000.00"})
    msg = SimpleNamespace(text="Acepto", interactive_title="", from_number="+525512345678")
    assert asyncio.run(router._handle_adjustment_response(msg)) is True
    assert llamadas == [("+525512345678", True)]
    assert "sucursal lo confirmará" in enviados[0]


def test_router_lets_the_message_through_when_nothing_is_pending(monkeypatch):
    router, _ = _router(None)
    msg = SimpleNamespace(text="no acepto", interactive_title="", from_number="+525512345678")
    assert asyncio.run(router._handle_adjustment_response(msg)) is False
