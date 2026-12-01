"""SDLC-WA-012 — el cliente del canal se resuelve por teléfono E.164 exacto.

- `521…` (formato con el que llega el `wa_id` de México) y `52…` son el mismo
  teléfono, y lo normaliza una sola función compartida con el ERP.
- Dos clientes cuyo teléfono comparte los últimos 10 dígitos ya no se
  confunden: se compara el teléfono normalizado completo.
- Si dos clientes activos tienen el mismo teléfono, no se adivina: la
  identidad queda sin resolver y el canal no le carga nada a ninguno (ni da de
  alta un tercero).
- El pago de Mercado Pago y la respuesta a un ajuste comparan igual.
"""
from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace

import pytest

from backend.shared.phone import to_e164
from whatsapp_service.erp.adjustment_approval import AdjustmentApprovalService
from whatsapp_service.erp.bridge import AmbiguousCustomerPhoneError, ERPBridge
from whatsapp_service.phone_number import normalize_to_e164

MX = "5215512345678"  # wa_id con el que Meta entrega un número de México


def test_521_and_52_are_the_same_identity():
    assert normalize_to_e164(MX) == "+525512345678"
    assert normalize_to_e164("+52 55 1234 5678") == "+525512345678"
    assert normalize_to_e164("5512345678") == "+525512345678"
    assert to_e164(MX) == normalize_to_e164(MX)
    assert normalize_to_e164("+1 (555) 123-4567") == "+15551234567"


def _bridge_with(rows):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE clientes (id TEXT PRIMARY KEY, nombre TEXT, telefono TEXT,"
                 " activo INTEGER, credit_limit REAL DEFAULT 0, credit_balance REAL DEFAULT 0)")
    conn.executemany("INSERT INTO clientes (id, nombre, telefono, activo) VALUES (?,?,?,1)", rows)
    bridge = ERPBridge(":memory:")
    bridge._conn = conn
    return bridge


def test_same_last_ten_digits_in_another_country_is_not_the_customer():
    bridge = _bridge_with([("c-us", "Cliente EUA", "+1 5512345678")])
    assert bridge.find_cliente_by_phone(MX) is None


def test_exact_phone_wins_over_a_suffix_match():
    bridge = _bridge_with([("c-us", "Cliente EUA", "+15512345678"),
                           ("c-mx", "Cliente MX", "55 1234 5678")])
    assert bridge.find_cliente_by_phone(MX)["id"] == "c-mx"


def test_two_customers_with_the_same_phone_are_not_guessed():
    bridge = _bridge_with([("c-1", "Ana", "5512345678"), ("c-2", "Beto", "+52 55 1234 5678")])
    with pytest.raises(AmbiguousCustomerPhoneError) as exc:
        bridge.find_cliente_by_phone(MX)
    assert set(exc.value.customer_ids) == {"c-1", "c-2"}


def test_ambiguous_identity_is_neither_assigned_nor_registered(monkeypatch):
    from whatsapp_service.router import message_router as mr

    sent = []

    async def _send_text(phone, text):
        sent.append((phone, text))

    monkeypatch.setattr(mr, "send_text", _send_text)
    started = []

    class _Registro:
        async def iniciar(self, ctx, name):
            started.append(name)

    class _Erp:
        def find_cliente_by_phone(self, phone):
            raise AmbiguousCustomerPhoneError(phone, ["c-1", "c-2"])

    saved = []
    ctx = SimpleNamespace(cliente_id=None, cliente_nombre="", phone=MX,
                          state=mr.FlowState.IDLE)
    router = SimpleNamespace(erp=_Erp(), registro_flow=_Registro(),
                             store=SimpleNamespace(save=saved.append))
    rc = SimpleNamespace(router=router, ctx=ctx,
                         msg=SimpleNamespace(from_number=MX, contact_name="Ana"))

    handled = asyncio.run(mr.CustomerIdentificationMiddleware().handle(rc))

    assert handled is True
    assert ctx.cliente_id is None
    assert started == []
    assert len(sent) == 1


def test_mercadopago_payment_phone_is_compared_exactly(monkeypatch):
    from whatsapp_service.webhook import mercadopago as mp

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE clientes (id TEXT, telefono TEXT)")
    conn.execute("CREATE TABLE ventas (id TEXT, folio TEXT, total TEXT, estado TEXT, cliente_id TEXT)")
    conn.execute("INSERT INTO clientes VALUES ('c-us', '+15512345678')")
    conn.execute("INSERT INTO ventas VALUES ('v-1', 'F-1', '100.00', 'pendiente_wa', 'c-us')")
    monkeypatch.setattr(mp, "_erp_bridge", SimpleNamespace(db=conn))
    from decimal import Decimal

    sale, reason = mp._match_sale(f"v-1:{MX}", Decimal("100.00"), "MXN")
    assert sale is None and reason == "teléfono no coincide"

    conn.execute("UPDATE clientes SET telefono='5512345678'")
    sale, reason = mp._match_sale(f"v-1:{MX}", Decimal("100.00"), "MXN")
    assert reason is None and sale["venta_id"] == "v-1"


def test_adjustment_response_does_not_reach_another_country_customer():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE delivery_orders (id TEXT, folio TEXT, venta_id TEXT, total TEXT,"
                 " cliente_tel TEXT, cliente_nombre TEXT)")
    conn.execute("CREATE TABLE delivery_items (id TEXT, delivery_id TEXT, adjustment_status TEXT,"
                 " adjustment_requested_at TEXT)")
    conn.execute("INSERT INTO delivery_orders VALUES ('o-us', 'F-US', NULL, '0', '+15512345678', 'EUA')")
    conn.execute("INSERT INTO delivery_items VALUES ('i-us', 'o-us', 'pending_customer', '2026-01-01')")
    service = AdjustmentApprovalService(conn)

    assert service.has_pending_for_phone(MX) is False
    assert service.respond_latest_for_phone(MX, accepted=False)["ok"] is False
