"""SDLC-PAY-009 — adaptador de Mercado Pago Orders API con el SDK oficial.

El SDK real (`mercadopago`) habla con un SERVIDOR FALSO inyectado como su
cliente HTTP: ninguna prueba sale a la red ni usa credenciales reales.
"""
from __future__ import annotations

import importlib
import json
import sqlite3
from decimal import Decimal

import pytest
from mercadopago.http import HttpClient

from backend.application.payments.use_cases import (
    CancelPaymentIntentUseCase,
    CreatePaymentIntentUseCase,
    RefreshPaymentIntentUseCase,
)
from backend.domain.payments.enums import PaymentIntentStatus as S
from backend.domain.payments.ports import PaymentProviderError, PaymentProviderPort
from backend.infrastructure.payments.mercado_pago_orders_provider import MercadoPagoOrdersProvider
from backend.infrastructure.payments.mercado_pago_status_acl import translate_status
from backend.shared.ids import new_uuid

_M460 = importlib.import_module("migrations.standalone.460_payment_intents")
TOKEN = "APP_USR-token-de-prueba-falso"
TERMINAL = "NEWLAND_N950__N950NCB801293324"


class FakeMercadoPago(HttpClient):
    """Servidor falso: el cliente HTTP del SDK, sin red."""

    def __init__(self) -> None:
        self.orders: dict[str, dict] = {}
        self.by_key: dict[str, str] = {}
        self.calls: list[dict] = []
        self.lose_next_response = False
        self.next_status: int | None = None
        self.next_body: dict | None = None
        self.cancel_status = 200

    def _record(self, method, url, headers, data):
        self.calls.append({"method": method, "url": url, "headers": dict(headers),
                           "data": json.loads(data) if data else None})

    def _override(self):
        if self.next_status is not None:
            status, body = self.next_status, self.next_body
            self.next_status = self.next_body = None
            return {"status": status, "response": body}
        return None

    def post(self, url, headers, data=None, params=None, timeout=None, maxretries=None):
        self._record("POST", url, headers, data)
        forced = self._override()
        if forced:
            return forced
        if url.endswith("/v1/orders"):
            key = headers.get("x-idempotency-key")
            body = json.loads(data)
            oid = self.by_key.get(key)
            if oid is None:
                oid = f"ORD01J{len(self.orders) + 1:020d}"
                self.by_key[key] = oid
                self.orders[oid] = {
                    "id": oid, "type": "point", "user_id": 123456,
                    "external_reference": body["external_reference"], "currency": "MXN",
                    "status": "created", "status_detail": "created",
                    "transactions": {"payments": [{
                        "id": f"PAY{oid[3:]}", "status": "created",
                        "amount": body["transactions"]["payments"][0]["amount"]}]},
                }
            if self.lose_next_response:
                self.lose_next_response = False
                raise TimeoutError("respuesta perdida (simulada)")
            return {"status": 201, "response": dict(self.orders[oid])}
        if url.endswith("/cancel"):
            oid = url.split("/")[-2]
            if self.cancel_status == 200:
                self.orders[oid]["status"] = "canceled"
                self.orders[oid]["status_detail"] = "canceled"
                return {"status": 200, "response": dict(self.orders[oid])}
            return {"status": self.cancel_status,
                    "response": {"errors": [{"code": "cannot_cancel_order"}]}}
        return {"status": 404, "response": None}

    def get(self, url, headers, params=None, timeout=None, maxretries=None):
        self._record("GET", url, headers, None)
        forced = self._override()
        if forced:
            return forced
        oid = url.rsplit("/", 1)[-1]
        if oid not in self.orders:
            return {"status": 404, "response": {"errors": [{"code": "order_not_found"}]}}
        return {"status": 200, "response": dict(self.orders[oid])}

    def process(self, oid, status="processed", detail="processed"):
        self.orders[oid]["status"] = status
        self.orders[oid]["status_detail"] = detail


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    _M460.run(c)
    yield c
    c.close()


@pytest.fixture
def mp():
    return FakeMercadoPago()


def _provider(mp, **kw):
    return MercadoPagoOrdersProvider(access_token=TOKEN, terminal_id=TERMINAL, http_client=mp,
                                     **kw)


def _crear(conn, provider, *, operation_id=None, method="POINT", amount="300.50"):
    return CreatePaymentIntentUseCase(provider, feature_gate=lambda *a, **k: True).execute(
        conn, operation_id=operation_id or new_uuid(), aggregate_type="SALE",
        aggregate_id=new_uuid(), branch_id=new_uuid(), channel="POS", method=method,
        purpose="FULL", amount=Decimal(amount), actor_user_id="cajero")


def test_cumple_el_puerto_y_no_expone_el_token(mp):
    provider = _provider(mp)
    assert isinstance(provider, PaymentProviderPort)
    assert TOKEN not in repr(provider)


def test_crea_la_orden_point_con_la_clave_de_idempotencia_de_la_intencion(conn, mp):
    r = _crear(conn, _provider(mp))
    assert r.success and r.intent.status is S.PENDING
    llamada = mp.calls[-1]
    assert llamada["url"].endswith("/v1/orders")
    assert llamada["headers"]["x-idempotency-key"] == r.intent.idempotency_key
    assert llamada["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert llamada["data"] == {
        "type": "point", "external_reference": r.intent.id,
        "description": f"Venta {r.intent.id[-8:]}",
        "transactions": {"payments": [{"amount": "300.50"}]},
        "config": {"point": {"terminal_id": TERMINAL, "print_on_terminal": "no_ticket"}},
    }
    assert r.intent.provider_order_id in mp.orders


def test_respuesta_perdida_reintenta_con_la_misma_clave_y_no_duplica(conn, mp):
    provider = _provider(mp)
    op = new_uuid()
    mp.lose_next_response = True
    primero = _crear(conn, provider, operation_id=op)
    assert primero.code == "PROVIDER_UNKNOWN" and primero.intent.status is S.UNKNOWN
    segundo = CreatePaymentIntentUseCase(provider, feature_gate=lambda *a, **k: True).execute(
        conn, operation_id=op, aggregate_type="SALE", aggregate_id=primero.intent.aggregate_id,
        branch_id=new_uuid(), channel="POS", method="POINT", purpose="FULL",
        amount=Decimal("300.50"), actor_user_id="cajero")
    assert segundo.replayed and segundo.intent.status is S.PENDING
    claves = {c["headers"]["x-idempotency-key"] for c in mp.calls if c["method"] == "POST"}
    assert claves == {primero.intent.idempotency_key}
    assert len(mp.orders) == 1


@pytest.mark.parametrize("status,code,esperado", [
    (500, "internal_error", S.UNKNOWN),
    (401, "unauthorized", S.REJECTED),
    (409, "already_queued_order_for_terminal", S.REJECTED),
])
def test_errores_mapeados_desconocido_no_es_rechazado(conn, mp, status, code, esperado):
    mp.next_status, mp.next_body = status, {"errors": [{"code": code}]}
    r = _crear(conn, _provider(mp))
    assert r.intent.status is esperado


def test_la_consulta_aprueba_solo_lo_procesado_y_acreditado(conn, mp):
    provider = _provider(mp)
    r = _crear(conn, provider)
    mp.process(r.intent.provider_order_id)
    out = RefreshPaymentIntentUseCase(provider, expected_collector_id="123456").execute(
        conn, intent_id=r.intent.id)
    assert out.intent.status is S.APPROVED
    assert out.intent.provider_payment_id.startswith("PAY")
    # Procesada con reembolso parcial: a revisión, nunca aprobada en automático.
    assert translate_status("processed", "partially_refunded") is S.REVIEW_REQUIRED


def test_cuenta_distinta_va_a_revision(conn, mp):
    provider = _provider(mp)
    r = _crear(conn, provider)
    mp.process(r.intent.provider_order_id)
    out = RefreshPaymentIntentUseCase(provider, expected_collector_id="999").execute(
        conn, intent_id=r.intent.id)
    assert out.code == "PROVIDER_MISMATCH" and out.intent.status is S.REVIEW_REQUIRED


def test_cancelar_en_terminal_queda_pendiente_y_procesada_no_se_cancela(conn, mp):
    provider = _provider(mp)
    r = _crear(conn, provider)
    out = CancelPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    assert out.success and out.intent.status is S.CANCELLED
    cancel = [c for c in mp.calls if c["url"].endswith("/cancel")][-1]
    assert cancel["headers"]["x-allow-cancelable-status"] == "at_terminal"
    assert cancel["headers"]["x-idempotency-key"] != r.intent.idempotency_key

    otro = _crear(conn, provider)
    mp.cancel_status = 202
    mp.orders[otro.intent.provider_order_id]["status"] = "at_terminal"
    out = CancelPaymentIntentUseCase(provider).execute(conn, intent_id=otro.intent.id)
    assert out.code == "CANCEL_PENDING"

    tercero = _crear(conn, provider)
    mp.cancel_status = 409
    mp.process(tercero.intent.provider_order_id)
    out = CancelPaymentIntentUseCase(provider).execute(conn, intent_id=tercero.intent.id)
    assert out.code == "ALREADY_APPROVED" and out.intent.status is S.APPROVED


def test_sin_terminal_o_metodo_no_soportado_no_llama_a_la_red(conn, mp):
    sin_terminal = MercadoPagoOrdersProvider(access_token=TOKEN, http_client=mp)
    assert _crear(conn, sin_terminal).code == "PROVIDER_REJECTED"
    assert _crear(conn, _provider(mp), method="QR").code == "PROVIDER_REJECTED"
    assert mp.calls == []
    with pytest.raises(PaymentProviderError):
        MercadoPagoOrdersProvider(access_token=" ")


def test_orden_inexistente_y_consulta_sin_id(mp):
    provider = _provider(mp)
    assert provider.get_order(provider_order_id="ORD01NOEXISTE", external_reference="x") is None
    assert provider.get_order(provider_order_id=None, external_reference="x") is None
