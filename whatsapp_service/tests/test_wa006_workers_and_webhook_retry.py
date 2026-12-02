"""SDLC-WA-006 — trabajadores con el ciclo de vida y webhook que no pierde mensajes.

- El despachador de salida corre mientras vive el servicio (antes: nadie
  llamaba `run_once`, y un envío fallido nunca se reintentaba).
- El reclamo del outbox es exclusivo (dos procesos no envían el mismo
  mensaje) y no toca los avisos que encola y drena el ERP (`$.source`).
- Si procesar un mensaje entrante falla, el webhook ya no responde 200: suelta
  la marca de visto y responde 500, así Meta lo vuelve a entregar.
- Se procesan todos los mensajes del lote, no sólo el primero.
- El motor de recordatorios queda retirado explícitamente.
"""
from __future__ import annotations

import ast
import asyncio
import importlib
import inspect
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from _wa_test_runtime import fake_runtime, wire

from backend.infrastructure.db.schema.whatsapp_schema import create_whatsapp_schema
from backend.shared.ids import new_uuid
from whatsapp_service.application.outbound_message_service import OutboundMessageService
from whatsapp_service.domain.whatsapp.enums import OutboxMessageStatus
from whatsapp_service.infrastructure.persistence.sqlite_outbox_repository import (
    SqliteWhatsAppOutboxRepository,
)
from whatsapp_service.infrastructure.webhooks.outbound_dispatcher import OutboundDispatcher
from whatsapp_service.middleware.rate_limiter import RateLimiter
from whatsapp_service.state.conversation import ConversationStore
from whatsapp_service.webhook import whatsapp as wa_webhook

_SERVICE_ROOT = Path(__file__).resolve().parents[1]


class _Gateway:
    def __init__(self):
        self.sent = []

    async def send_text(self, *, to, body):
        self.sent.append((to, body))
        return {"ok": True}

    async def send_template(self, **kwargs):
        self.sent.append(kwargs)
        return {"ok": True}


class _Root:
    def __init__(self, conn, gateway=None):
        self.outbox = SqliteWhatsAppOutboxRepository(conn)
        self.provider_gateway = gateway or _Gateway()
        self.outbound_dispatcher = wire(OutboundDispatcher, self)


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "canal.sqlite"
    conn = sqlite3.connect(path)
    create_whatsapp_schema(conn)
    conn.close()
    return path


# ── Trabajadores ─────────────────────────────────────────────────────────────

def test_channel_workers_drain_the_outbox_while_running(db_path):
    from whatsapp_service.bootstrap.channel_workers import ChannelWorkers

    conn = sqlite3.connect(db_path)
    root = _Root(conn)
    message = wire(OutboundMessageService, root).enqueue_text(
        destination_phone="+525512345678", body="Hola")

    async def scenario():
        workers = ChannelWorkers(dispatcher=root.outbound_dispatcher, interval_seconds=0.01)
        workers.start()
        assert workers.running
        for _ in range(200):
            if root.outbox.get_by_id(message.id).status == OutboxMessageStatus.SENT:
                break
            await asyncio.sleep(0.01)
        await workers.stop()
        assert not workers.running

    asyncio.run(scenario())
    assert root.outbox.get_by_id(message.id).status == OutboxMessageStatus.SENT
    assert root.provider_gateway.sent == [("+525512345678", "Hola")]


def test_lifespan_starts_and_stops_the_channel_workers():
    """`lifecycle.lifespan` arranca los trabajadores y los detiene antes de cerrar
    la conexión del ERP (los `callback` del `ExitStack` corren al final). Desde
    SDLC-WA-016 los construye `build_channel_runtime`."""
    tree = ast.parse((_SERVICE_ROOT / "bootstrap" / "lifecycle.py").read_text(encoding="utf-8"))
    lifespan = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan")
    runtime_tree = ast.parse(
        (_SERVICE_ROOT / "bootstrap" / "channel_runtime.py").read_text(encoding="utf-8"))
    builder = next(n for n in ast.walk(runtime_tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "build_channel_runtime")
    source = ast.unparse(lifespan) + "\n" + ast.unparse(builder)
    assert "ChannelWorkers(" in source
    assert ".start()" in source
    finally_blocks = [n for n in ast.walk(lifespan) if isinstance(n, ast.Try) and n.finalbody]
    assert any("stop()" in ast.unparse(f) for t in finally_blocks for f in t.finalbody)


def test_outbox_claim_is_exclusive_between_processes(db_path):
    a = sqlite3.connect(db_path)
    b = sqlite3.connect(db_path)
    root_a, root_b = _Root(a), _Root(b)
    wire(OutboundMessageService, root_a).enqueue_text(destination_phone="+525512345678", body="Hola")

    first = root_a.outbox.claim_due(limit=10)
    second = root_b.outbox.claim_due(limit=10)

    assert len(first) == 1
    assert second == []


def test_outbox_dispatcher_leaves_erp_owned_notices_to_their_drainer(db_path):
    """Los avisos de Pedidos (SDLC-ORD-006) los drena el ERP; si el canal también
    los tomara, el cliente recibiría el aviso dos veces."""
    conn = sqlite3.connect(db_path)
    root = _Root(conn)
    erp_id = new_uuid()
    conn.execute(
        "INSERT INTO whatsapp_outbox (id, destination_phone, payload_json, operation_id,"
        " status, attempts, created_at) VALUES (?,?,?,?, 'PENDING', 0, '2026-01-01T00:00:00+00:00')",
        (erp_id, "+525512345678",
         json.dumps({"kind": "text", "body": "Tu pedido salió", "source": "orders_delivery"}),
         f"{new_uuid()}:aviso"))
    conn.commit()

    assert asyncio.run(root.outbound_dispatcher.run_once()) == 0
    row = conn.execute("SELECT status, attempts FROM whatsapp_outbox WHERE id=?", (erp_id,)).fetchone()
    assert row == ("PENDING", 0)
    assert root.provider_gateway.sent == []


# ── Webhook ──────────────────────────────────────────────────────────────────

def _payload(*message_ids):
    return {"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": "pn-1"},
        "messages": [{"id": mid, "from": "5215550001111", "timestamp": "1700000000",
                      "type": "text", "text": {"body": "hola"}} for mid in message_ids],
    }}]}]}


class _Router:
    def __init__(self, fail_ids=()):
        self.fail_ids = set(fail_ids)
        self.calls = []

    async def route(self, msg, cfg):
        self.calls.append(msg.message_id)
        if msg.message_id in self.fail_ids:
            raise RuntimeError("ERP no disponible")


class _NumberRouter:
    def route(self, msg):
        return object()


@pytest.fixture()
def webhook(monkeypatch, tmp_path):
    monkeypatch.setattr("whatsapp_service.config.settings.get_app_secret", lambda: "")
    monkeypatch.setattr("whatsapp_service.config.settings.allow_unsigned_webhooks", lambda: True)
    store = ConversationStore(str(tmp_path / "conversaciones.sqlite"))
    app = FastAPI()
    app.include_router(wa_webhook.router)
    client = TestClient(app)
    client.store = store

    def use_router(message_router):
        app.state.runtime = fake_runtime(
            message_router=message_router, number_router=_NumberRouter(), store=store,
            rate_limiter=RateLimiter())

    client.use_router = use_router
    yield client
    store.db.close()


def test_failed_processing_is_not_acknowledged_and_meta_redelivery_is_processed(webhook, monkeypatch):
    failing = _Router(fail_ids={"wamid-1"})
    webhook.use_router(failing)

    resp = webhook.post("/webhook", json=_payload("wamid-1"))

    assert resp.status_code == 500
    assert not webhook.store.is_duplicate("wamid-1")

    healthy = _Router()
    webhook.use_router(healthy)
    resp = webhook.post("/webhook", json=_payload("wamid-1"))

    assert resp.status_code == 200
    assert healthy.calls == ["wamid-1"]
    assert webhook.store.is_duplicate("wamid-1")


def test_every_message_of_a_batch_is_processed_and_duplicates_are_skipped(webhook, monkeypatch):
    router = _Router()
    webhook.use_router(router)

    assert webhook.post("/webhook", json=_payload("wamid-a", "wamid-b")).status_code == 200
    assert router.calls == ["wamid-a", "wamid-b"]

    assert webhook.post("/webhook", json=_payload("wamid-a", "wamid-b")).status_code == 200
    assert router.calls == ["wamid-a", "wamid-b"]


def test_one_failure_in_a_batch_only_releases_that_message(webhook, monkeypatch):
    webhook.use_router(_Router(fail_ids={"wamid-y"}))

    assert webhook.post("/webhook", json=_payload("wamid-x", "wamid-y")).status_code == 500
    assert webhook.store.is_duplicate("wamid-x")
    assert not webhook.store.is_duplicate("wamid-y")


# ── Recordatorios ────────────────────────────────────────────────────────────

def test_reminder_engine_is_explicitly_retired():
    """Nadie lo instanciaba, sus eventos no tenían consumidor y su tabla choca con
    `wa_reminder_queue.id TEXT` del ERP. Se retira en vez de fingir que existe."""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("whatsapp_service.state.reminder_engine")
    from whatsapp_service.flows.base_flow import BaseFlow

    assert "reminders" not in inspect.signature(BaseFlow.__init__).parameters
    for flow in ("pedido_flow.py", "cotizacion_flow.py"):
        assert "self.reminders" not in (_SERVICE_ROOT / "flows" / flow).read_text(encoding="utf-8")
