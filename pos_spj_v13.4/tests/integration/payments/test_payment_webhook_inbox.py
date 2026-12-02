"""SDLC-PAY-010 — webhook central de pagos con inbox durable.

Antes el backend no tenía receptor y su verificador de `x-signature` no tenía
ventana de `ts`, leía `data.id` de una cabecera inventada y distinguía
mayúsculas en las cabeceras. Aquí: firma verificada, el evento se GUARDA antes
de responder 200, deduplicación por id de notificación, y un worker con
reintentos y dead-letter que sólo consulta al proveedor (falso) y compara
monto, moneda, referencia y cuenta antes de cambiar la intención.
"""
from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import sqlite3
import time
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routers.payment_webhooks import MAX_BODY_BYTES, router
from backend.application.payments.use_cases import (
    PAYMENTS_FEATURE_FLAG,
    CreatePaymentIntentUseCase,
)
from backend.application.payments.webhooks import (
    PaymentWebhookReceiver,
    ProcessProviderNotificationsUseCase,
    inbox_metrics,
)
from backend.domain.integrations.enums import WebhookSignatureScheme
from backend.domain.payments.enums import PaymentIntentStatus as S
from backend.domain.payments.ports import PaymentProviderUnavailableError
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.infrastructure.db.schema.feature_flags_schema import create_feature_flags_schema
from backend.infrastructure.integrations.webhook_signature_verifier import (
    WebhookSignatureVerifier,
)
from backend.infrastructure.payments.fake_provider import FakePaymentProvider
from backend.shared.ids import new_uuid

SECRET = "mp-webhook-secret"
COLLECTOR = "COLLECTOR-1"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:", check_same_thread=False)
    c.row_factory = sqlite3.Row
    create_feature_flags_schema(c)
    importlib.import_module("migrations.standalone.460_payment_intents").run(c)
    importlib.import_module("migrations.standalone.461_payment_provider_events").run(c)
    yield c
    c.close()


@pytest.fixture
def provider():
    return FakePaymentProvider(collector_id=COLLECTOR)


@pytest.fixture
def client(conn):
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.payment_webhook_receiver = PaymentWebhookReceiver(
        conn, secret=SECRET, expected_user_id=COLLECTOR, expected_live_mode=False)
    return TestClient(app)


def _intent(conn, provider, amount="300.00"):
    branch = new_uuid()
    flag = conn.execute("SELECT id FROM ff_flags WHERE code=?",
                        (PAYMENTS_FEATURE_FLAG,)).fetchone()
    conn.execute("INSERT INTO ff_rules (id, flag_id, scope_type, scope_id, enabled,"
                 " rollout_percentage, active, created_at, updated_at)"
                 " VALUES (?,?,'BRANCH',?,1,100,1,'x','x')", (new_uuid(), flag[0], branch))
    conn.commit()
    r = CreatePaymentIntentUseCase(provider).execute(
        conn, operation_id=new_uuid(), aggregate_type="SALE", aggregate_id=new_uuid(),
        branch_id=branch, channel="POS", method="POINT", purpose="FULL",
        amount=Decimal(amount), actor_user_id="cajero")
    assert r.success, r.message
    return r.intent


def _sign(data_id, request_id, ts=None):
    ts = str(ts if ts is not None else int(time.time() * 1000))
    manifest = f"id:{data_id.lower()};request-id:{request_id};ts:{ts};"
    v1 = hmac.new(SECRET.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return f"ts={ts},v1={v1}"


def _post(client, resource_id, *, notification_id=None, topic="order", ts=None,
          secret_ok=True, body=None, query_id=None, headers_lower=True, user_id=COLLECTOR):
    request_id = new_uuid()
    payload = body if body is not None else json.dumps({
        "id": notification_id or new_uuid(), "type": topic, "action": f"{topic}.updated",
        "live_mode": False, "user_id": user_id, "data": {"id": resource_id}}).encode()
    signature = _sign(query_id or resource_id, request_id, ts) if secret_ok else "ts=1,v1=bad"
    names = ("x-signature", "x-request-id") if headers_lower else ("X-Signature", "X-Request-Id")
    return client.post(
        "/api/v1/payments/webhooks/mercadopago",
        params={"data.id": query_id or resource_id, "type": topic},
        content=payload, headers={names[0]: signature, names[1]: request_id,
                                  "content-type": "application/json"})


def _eventos(conn):
    return conn.execute("SELECT status, resource_id, attempts FROM payment_provider_events"
                        ).fetchall()


# ── verificador ──────────────────────────────────────────────────────────
def test_el_verificador_exige_ventana_de_ts_query_y_cabeceras_sin_mayusculas():
    v = WebhookSignatureVerifier()
    now = int(time.time() * 1000)
    fresh = {"x-signature": _sign("ORD-1", "r1", now), "x-request-id": "r1"}
    assert v.verify(scheme=WebhookSignatureScheme.MERCADOPAGO_TS_V1, headers=fresh, body=b"",
                    secret=SECRET, query={"data.id": "ORD-1"}) is True
    old = {"X-Signature": _sign("ORD-1", "r1", now - 3_600_000), "X-Request-Id": "r1"}
    assert v.verify(scheme=WebhookSignatureScheme.MERCADOPAGO_TS_V1, headers=old, body=b"",
                    secret=SECRET, query={"data.id": "ORD-1"}) is False
    # `data.id` sale del query; la cabecera inventada `data_id` no cuenta.
    fake = {**fresh, "data_id": "ORD-1"}
    assert v.verify(scheme=WebhookSignatureScheme.MERCADOPAGO_TS_V1, headers=fake, body=b"",
                    secret=SECRET, query={}) is False


# ── receptor ─────────────────────────────────────────────────────────────
def test_firma_invalida_no_se_guarda(conn, client):
    r = _post(client, "ORD-1", secret_ok=False)
    assert r.status_code == 401
    assert _eventos(conn) == []


def test_replay_con_ts_viejo_se_rechaza(conn, client):
    r = _post(client, "ORD-1", ts=int(time.time() * 1000) - 3_600_000)
    assert r.status_code == 401
    assert _eventos(conn) == []


def test_valido_se_guarda_antes_de_responder_y_el_duplicado_no(conn, client):
    nid = new_uuid()
    a = _post(client, "ORD-1", notification_id=nid, headers_lower=False)
    b = _post(client, "ORD-1", notification_id=nid)
    assert a.status_code == 200 and b.status_code == 200
    assert b.json()["duplicate"] is True
    assert [(e[0], e[1]) for e in _eventos(conn)] == [("RECEIVED", "ORD-1")]


def test_cuerpo_manipulado_no_coincide_con_el_query(conn, client):
    body = json.dumps({"id": new_uuid(), "type": "order", "live_mode": False,
                       "user_id": COLLECTOR, "data": {"id": "ORD-OTRO"}}).encode()
    r = _post(client, "ORD-1", body=body)
    assert r.status_code == 400
    assert _eventos(conn) == []


def test_otra_cuenta_o_ambiente_se_rechaza(conn, client):
    assert _post(client, "ORD-1", user_id="OTRA-CUENTA").status_code == 400
    assert _eventos(conn) == []


def test_cuerpo_grande_o_json_invalido(conn, client):
    grande = b"{" + b" " * (MAX_BODY_BYTES + 10) + b"}"
    assert _post(client, "ORD-1", body=grande).status_code == 413
    assert _post(client, "ORD-1", body=b"no-json").status_code == 400
    assert _eventos(conn) == []


def test_sin_receptor_configurado_responde_503(conn):
    app = FastAPI()
    app.include_router(router, prefix="/api")
    r = TestClient(app).post("/api/v1/payments/webhooks/mercadopago", content=b"{}")
    assert r.status_code == 503


# ── worker ───────────────────────────────────────────────────────────────
def _worker(provider):
    return ProcessProviderNotificationsUseCase(provider, expected_collector_id=COLLECTOR)


def test_el_worker_consulta_y_aprueba(conn, client, provider):
    intent = _intent(conn, provider)
    provider.set_status(intent.provider_order_id, "processed", payment_id="PAY-1",
                        status_detail="accredited")
    _post(client, intent.provider_order_id)

    report = _worker(provider).execute(conn)

    assert report["processed"] == 1
    assert PaymentIntentRepository(conn).get(intent.id).status is S.APPROVED
    assert _eventos(conn)[0][0] == "PROCESSED"
    assert provider.get_calls >= 1


def test_el_webhook_no_es_autorizacion_sin_consulta(conn, client, provider):
    """El cuerpo dice lo que quiera: manda lo que diga el proveedor."""
    intent = _intent(conn, provider)
    _post(client, intent.provider_order_id, topic="order")
    _worker(provider).execute(conn)
    assert PaymentIntentRepository(conn).get(intent.id).status is S.PENDING


def test_fuera_de_orden_no_retrocede(conn, client, provider):
    intent = _intent(conn, provider)
    provider.set_status(intent.provider_order_id, "processed", payment_id="PAY-1")
    _post(client, intent.provider_order_id)
    _worker(provider).execute(conn)
    provider.set_status(intent.provider_order_id, "failed")
    _post(client, intent.provider_order_id)
    _worker(provider).execute(conn)
    assert PaymentIntentRepository(conn).get(intent.id).status is S.APPROVED


def test_monto_o_cuenta_manipulados_en_el_proveedor_quedan_en_revision(conn, client, provider):
    intent = _intent(conn, provider)
    provider.set_status(intent.provider_order_id, "processed", payment_id="PAY-1",
                        amount=Decimal("1.00"))
    _post(client, intent.provider_order_id)
    _worker(provider).execute(conn)
    assert PaymentIntentRepository(conn).get(intent.id).status is S.REVIEW_REQUIRED

    other = _intent(conn, provider)
    provider.set_status(other.provider_order_id, "processed", payment_id="PAY-2",
                        collector_id="OTRA")
    _post(client, other.provider_order_id)
    _worker(provider).execute(conn)
    assert PaymentIntentRepository(conn).get(other.id).status is S.REVIEW_REQUIRED


def test_recurso_desconocido_se_ignora(conn, client, provider):
    _post(client, "ORD-NADIE")
    report = _worker(provider).execute(conn)
    assert report["ignored"] == 1
    assert _eventos(conn)[0][0] == "IGNORED"


class _Caido(FakePaymentProvider):
    def get_order(self, **kw):
        raise PaymentProviderUnavailableError("sin red")


def test_reintentos_con_backoff_y_dead_letter(conn, client, provider):
    intent = _intent(conn, provider)
    _post(client, intent.provider_order_id)
    caido = _Caido()
    worker = ProcessProviderNotificationsUseCase(caido, max_attempts=3)

    worker.execute(conn)
    fila = conn.execute("SELECT status, attempts, next_attempt_at FROM payment_provider_events"
                        ).fetchone()
    assert (fila[0], fila[1]) == ("RECEIVED", 1) and fila[2]
    # El backoff lo deja para después: otra corrida inmediata no lo toca.
    assert worker.execute(conn)["retried"] == 0
    for _ in range(3):
        conn.execute("UPDATE payment_provider_events SET next_attempt_at='2000-01-01T00:00:00'")
        worker.execute(conn)
    assert _eventos(conn)[0][0] == "DEAD"
    assert inbox_metrics(conn) == {"RECEIVED": 0, "PROCESSED": 0, "IGNORED": 0, "DEAD": 1}
