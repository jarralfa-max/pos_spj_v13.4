"""SDLC-WA-010 — cada entrega del webhook queda registrada y una repetida se rechaza.

Antes la firma `X-Hub-Signature-256` de Meta se validaba, pero un cuerpo firmado
capturado se podía reenviar (el único freno era el dedupe por `message_id` del
almacén de conversación) y un intento con firma inválida sólo dejaba una línea
`logger.warning`: nada consultable. Mercado Pago tampoco guardaba su
`x-request-id`.

Ahora `whatsapp_webhook_deliveries` guarda el hash SHA-256 del cuerpo y el id del
evento del proveedor (único por proveedor y hash: la repetición no se procesa) y
`whatsapp_webhook_rejections` guarda cada intento rechazado (sin secretos), con
un contador por ventana para alertas.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

SECRET = "app-secret-de-prueba"


def _channel_db():
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(":memory:")
    migrate_channel_schema(conn)
    return conn


def _payload(msg_id="wamid.A1", body="hola"):
    return {"object": "whatsapp_business_account", "entry": [{"id": "waba-1", "changes": [{"value": {
        "metadata": {"phone_number_id": "pn-1"},
        "messages": [{"id": msg_id, "from": "5215550001111", "timestamp": "1700000000",
                      "type": "text", "text": {"body": body}}]}}]}]}


def _sign(raw: bytes, secret=SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


class _Req:
    def __init__(self, raw: bytes, signature: str):
        self._raw = raw
        self.headers = {"X-Hub-Signature-256": signature}
        self.client = SimpleNamespace(host="203.0.113.7")

    async def body(self):
        return self._raw


class _Store:
    """Almacén de conversación de prueba: cuenta los mensajes que se procesan."""

    def __init__(self):
        self.logged = []

    def is_duplicate(self, _mid):
        return False

    def log_message(self, message_id, *_args):
        self.logged.append(message_id)
        return True

    def forget_message(self, message_id):
        self.logged.remove(message_id)


def _runtime(conn, store, *, route=None):
    from whatsapp_service.bootstrap.composition_root import WhatsAppCompositionRoot
    from whatsapp_service.bootstrap.webhook_authenticator import WebhookAuthenticator

    root = WhatsAppCompositionRoot(conn)
    root.registry.register("whatsapp_webhook_authenticator", WebhookAuthenticator(lambda: SECRET))
    processed = []

    async def _route(msg, _cfg):
        if route is not None:
            await route(msg)
        processed.append(msg.message_id)

    runtime = SimpleNamespace(
        store=store, composition_root=root, rate_limiter=None,
        number_router=SimpleNamespace(route=lambda _m: object()),
        message_router=SimpleNamespace(route=_route))
    return runtime, processed


def _post(runtime, raw, signature):
    from whatsapp_service.webhook import whatsapp as wh

    return asyncio.run(wh.receive_message(_Req(raw, signature), runtime))


def test_a_replayed_signed_delivery_is_not_processed_twice():
    conn = _channel_db()
    store = _Store()
    runtime, processed = _runtime(conn, store)
    raw = json.dumps(_payload()).encode()

    first = _post(runtime, raw, _sign(raw))
    # El atacante reenvía el MISMO cuerpo firmado; el almacén de conversación
    # ya lo olvidó (purga, otra base, reinicio): el registro de entregas manda.
    store.logged.clear()
    second = _post(runtime, raw, _sign(raw))

    assert first == {"status": "ok"}
    assert second == {"status": "duplicate"}
    assert processed == ["wamid.A1"]
    row = conn.execute("SELECT provider, payload_sha256, provider_event_id "
                       "FROM whatsapp_webhook_deliveries").fetchall()
    assert row == [("meta", hashlib.sha256(raw).hexdigest(), "wamid.A1")]
    replay = conn.execute("SELECT provider, reason FROM whatsapp_webhook_rejections").fetchall()
    assert replay == [("meta", "replay")]


def test_a_failed_delivery_is_released_so_the_provider_retry_is_processed():
    conn = _channel_db()
    store = _Store()
    calls = {"n": 0}

    async def _flaky(_msg):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("ERP caído")

    runtime, processed = _runtime(conn, store, route=_flaky)
    raw = json.dumps(_payload("wamid.B2")).encode()

    first = _post(runtime, raw, _sign(raw))
    retry = _post(runtime, raw, _sign(raw))

    assert getattr(first, "status_code", None) == 500
    assert retry == {"status": "ok"}
    assert processed == ["wamid.B2"]
    assert conn.execute("SELECT COUNT(*) FROM whatsapp_webhook_deliveries").fetchone()[0] == 1


def test_an_invalid_signature_leaves_a_queryable_rejection_without_secrets():
    conn = _channel_db()
    runtime, processed = _runtime(conn, _Store())
    raw = json.dumps(_payload("wamid.C3")).encode()

    resp = _post(runtime, raw, _sign(raw, secret="otro-secreto"))

    assert getattr(resp, "status_code", None) == 403
    assert processed == []
    rows = conn.execute(
        "SELECT provider, reason, client_host, payload_sha256 FROM whatsapp_webhook_rejections"
    ).fetchall()
    assert rows == [("meta", "invalid_signature", "203.0.113.7", hashlib.sha256(raw).hexdigest())]
    dump = "".join(str(r) for r in conn.execute("SELECT * FROM whatsapp_webhook_rejections"))
    assert SECRET not in dump and "otro-secreto" not in dump
    assert conn.execute("SELECT COUNT(*) FROM whatsapp_webhook_deliveries").fetchone()[0] == 0


def test_the_rejection_counter_reads_a_time_window():
    from whatsapp_service.infrastructure.webhooks.delivery_ledger import WebhookDeliveryLedger

    conn = _channel_db()
    ledger = WebhookDeliveryLedger(conn)
    ledger.record_rejection("meta", "invalid_signature", body=b"x", client_host="1.1.1.1")
    ledger.record_rejection("meta", "replay", body=b"y", client_host="1.1.1.1")
    ledger.record_rejection("mercadopago", "invalid_signature", body=b"z", client_host="1.1.1.1")
    hace_una_hora = datetime.now(timezone.utc) - timedelta(hours=1)

    assert ledger.count_rejections("meta", since=hace_una_hora) == 2
    assert ledger.count_rejections("mercadopago", since=hace_una_hora) == 1
    assert ledger.count_rejections("meta", since=datetime.now(timezone.utc) + timedelta(minutes=1)) == 0


def test_diagnostics_exposes_the_rejection_counter():
    from whatsapp_service.application.diagnostics_service import DiagnosticsService
    from whatsapp_service.infrastructure.webhooks.delivery_ledger import WebhookDeliveryLedger

    conn = _channel_db()
    WebhookDeliveryLedger(conn).record_rejection("meta", "invalid_signature", body=b"x")

    metrics = DiagnosticsService(connection=conn).get_metrics()

    assert metrics["webhook_rejections"]["last_hour"] == 1
    assert metrics["webhook_rejections"]["by_reason"] == {"invalid_signature": 1}


def test_migration_490_creates_the_ledger_on_an_existing_channel_schema():
    import importlib

    conn = sqlite3.connect(":memory:")
    from backend.infrastructure.db.schema.whatsapp_schema import create_whatsapp_schema

    create_whatsapp_schema(conn)  # base anterior a la 490, sin el registro
    mod = importlib.import_module("migrations.standalone.490_whatsapp_webhook_delivery_ledger")
    mod.run(conn)
    mod.run(conn)  # idempotente

    tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"whatsapp_webhook_deliveries", "whatsapp_webhook_rejections"} <= tablas
    from migrations.engine import MIGRATIONS

    assert any(m.version == "490" for m in MIGRATIONS)


def test_the_channel_refuses_to_start_without_the_ledger():
    from migrations.whatsapp_runtime import CHANNEL_TABLES

    assert {"whatsapp_webhook_deliveries", "whatsapp_webhook_rejections"} <= set(CHANNEL_TABLES)


@pytest.mark.parametrize("header", ["", "sha256=bad"])
def test_mercadopago_invalid_signature_is_recorded(monkeypatch, header):
    from whatsapp_service.webhook import mercadopago as mp

    conn = _channel_db()
    runtime, _processed = _runtime(conn, _Store())
    monkeypatch.setattr("whatsapp_service.config.settings.get_mp_webhook_secret", lambda: "mp-secret")
    raw = json.dumps({"action": "payment.updated", "data": {"id": "123"}}).encode()
    req = SimpleNamespace(headers={"x-signature": header, "x-request-id": "req-1"},
                          client=SimpleNamespace(host="198.51.100.4"))

    async def _body():
        return raw
    req.body = _body

    resp = asyncio.run(mp.mp_notification(req, "123", runtime))

    assert getattr(resp, "status_code", None) == 403
    rows = conn.execute("SELECT provider, reason, provider_event_id FROM whatsapp_webhook_rejections").fetchall()
    assert rows == [("mercadopago", "invalid_signature", "req-1")]


def test_mercadopago_replayed_request_id_is_not_processed_twice(monkeypatch):
    from whatsapp_service.webhook import mercadopago as mp

    conn = _channel_db()
    runtime, _processed = _runtime(conn, _Store())
    monkeypatch.setattr("whatsapp_service.config.settings.get_mp_webhook_secret", lambda: "")
    monkeypatch.setenv("WA_ALLOW_UNSIGNED_WEBHOOKS", "1")
    # Acción que no es de pago: se acepta sin consultar a Mercado Pago.
    raw = json.dumps({"action": "test.created", "data": {"id": "9"}}).encode()

    def _req():
        req = SimpleNamespace(headers={"x-request-id": "req-77"},
                              client=SimpleNamespace(host="198.51.100.4"))

        async def _body():
            return raw
        req.body = _body
        return req

    first = asyncio.run(mp.mp_notification(_req(), "9", runtime))
    second = asyncio.run(mp.mp_notification(_req(), "9", runtime))

    assert first == {"status": "ok"}
    assert second == {"status": "duplicate"}
    assert conn.execute("SELECT provider, provider_event_id FROM whatsapp_webhook_deliveries"
                        ).fetchall() == [("mercadopago", "req-77")]
