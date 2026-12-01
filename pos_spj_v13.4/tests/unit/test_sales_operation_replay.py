"""SDLC-ARQ-IDEM-002 — repetir un cobro, devolución o reverso ya aplicado con el
mismo `operation_id` devuelve el resultado original, no un error.

MEDIDO ANTES DEL CAMBIO (base a6ae261a): el segundo checkout fallaba con
INVALID_STATE (la venta ya estaba COMPLETED) y el cajero veía "no se pudo
finalizar la venta" de una venta que sí se cobró. Una devolución repetida
fallaba con RETURN_QUANTITY_EXCEEDED o se registraba dos veces si quedaba
cantidad.
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from backend.application.sales.use_cases.cart_use_cases import AddSaleLineUseCase, StartSaleUseCase
from backend.application.sales.use_cases.checkout_use_cases import CheckoutSaleUseCase
from backend.application.sales.use_cases.lifecycle_use_cases import BeginSaleCheckoutUseCase
from backend.application.sales.use_cases.payment_use_cases import RecordSalePaymentUseCase
from backend.application.sales.use_cases.return_use_cases import (
    ReturnSaleLineUseCase,
    ReverseSaleUseCase,
)
from backend.domain.sales.enums import SaleStatus
from backend.domain.sales.events import SaleEvents
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from backend.shared.ids import new_uuid
from tests.unit.test_sales_returns import (  # noqa: F401 (fixture)
    _PREP,
    _allow_all,
    _completed_sale,
    conn,
)


def _events(conn, name):
    return [json.loads(r["payload_json"]) for r in conn.execute(
        "SELECT payload_json FROM sales_outbox WHERE event_name=?", (name,))]


def _paid_sale(conn, *, quantity="4"):
    branch, cashier = new_uuid(), new_uuid()
    sale_id = StartSaleUseCase(_allow_all()).execute(
        conn, branch_id=branch, cashier_user_id=cashier, operation_id=new_uuid(),
        actor_user_id=cashier).entity_id
    AddSaleLineUseCase(_allow_all()).execute(
        conn, sale_id=sale_id, product_id=new_uuid(), quantity=Decimal(quantity),
        unit_price=Decimal("10.00"), actor_user_id=cashier, operation_id=new_uuid())
    BeginSaleCheckoutUseCase(_allow_all()).execute(
        conn, sale_id=sale_id, actor_user_id=cashier, operation_id=new_uuid())
    sale = SaleRepository(conn).get(sale_id)
    RecordSalePaymentUseCase(_allow_all()).execute(
        conn, sale_id=sale_id, method="CASH", amount=sale.totals.total,
        actor_user_id=cashier, operation_id=new_uuid())
    return sale_id, cashier


def _checkout(conn, sale_id, cashier, op):
    return CheckoutSaleUseCase(_allow_all(), **_PREP).execute(
        conn, sale_id=sale_id, actor_user_id=cashier, operation_id=op)


class TestCheckoutReplay:
    def test_the_same_checkout_returns_the_original_result(self, conn):
        sale_id, cashier = _paid_sale(conn)
        op = new_uuid()

        first = _checkout(conn, sale_id, cashier, op)
        again = _checkout(conn, sale_id, cashier, op)

        assert first.success and again.success, (first.message, again.message)
        assert again.data.get("replayed") is True
        assert again.entity_id == sale_id
        assert again.data["sale"].sale_number == first.data["sale"].sale_number
        assert len(_events(conn, SaleEvents.COMPLETED)) == 1

    def test_the_same_key_on_another_sale_is_a_conflict(self, conn):
        sale_id, cashier = _paid_sale(conn)
        other_id, _ = _paid_sale(conn)
        op = new_uuid()
        assert _checkout(conn, sale_id, cashier, op).success

        result = _checkout(conn, other_id, cashier, op)

        assert not result.success and result.error_code == "IDEMPOTENCY_CONFLICT"
        assert SaleRepository(conn).get(other_id).status is not SaleStatus.COMPLETED

    def test_a_new_key_on_a_completed_sale_still_fails(self, conn):
        sale_id, cashier = _paid_sale(conn)
        assert _checkout(conn, sale_id, cashier, new_uuid()).success
        result = _checkout(conn, sale_id, cashier, new_uuid())
        assert not result.success and result.error_code == "INVALID_STATE"

    def test_a_failed_checkout_is_not_recorded(self, conn):
        sale_id, cashier = _paid_sale(conn)
        op = new_uuid()
        # Sin el permiso no se aplica nada; el mismo op después sí cobra.
        from backend.application.sales.authorization import (
            DenyAllSalesPermissionCheckerForTests,
            SalesAuthorizationPolicy,
        )
        denied = CheckoutSaleUseCase(SalesAuthorizationPolicy(
            DenyAllSalesPermissionCheckerForTests()), **_PREP).execute(
            conn, sale_id=sale_id, actor_user_id=cashier, operation_id=op)
        assert not denied.success
        result = _checkout(conn, sale_id, cashier, op)
        assert result.success and not result.data.get("replayed")


class TestReturnReplay:
    def test_the_same_return_is_registered_once(self, conn):
        sale_id, cashier, _b, _p, line_id = _completed_sale(conn, quantity="3")
        op, manager = new_uuid(), new_uuid()

        def _return():
            return ReturnSaleLineUseCase(_allow_all()).execute(
                conn, sale_id=sale_id, line_id=line_id, quantity=Decimal("1"),
                reason="motivo", actor_user_id=cashier, authorizer_user_id=manager,
                operation_id=op)

        first, again = _return(), _return()

        assert first.success and again.success, (first.message, again.message)
        assert again.data.get("replayed") is True
        assert again.data["return_id"] == first.data["return_id"]
        assert again.data["amount"] == first.data["amount"]
        assert len(SaleRepository(conn).get(sale_id).returns) == 1
        assert len(_events(conn, SaleEvents.RETURNED)) == 1

    def test_the_same_key_for_another_quantity_is_a_conflict(self, conn):
        sale_id, cashier, _b, _p, line_id = _completed_sale(conn, quantity="3")
        op, manager = new_uuid(), new_uuid()
        kwargs = dict(sale_id=sale_id, line_id=line_id, reason="motivo",
                      actor_user_id=cashier, authorizer_user_id=manager, operation_id=op)
        assert ReturnSaleLineUseCase(_allow_all()).execute(
            conn, quantity=Decimal("1"), **kwargs).success

        result = ReturnSaleLineUseCase(_allow_all()).execute(
            conn, quantity=Decimal("2"), **kwargs)

        assert not result.success and result.error_code == "IDEMPOTENCY_CONFLICT"
        assert len(SaleRepository(conn).get(sale_id).returns) == 1


class TestReverseReplay:
    def test_the_same_reverse_returns_the_original_result(self, conn):
        sale_id, cashier, _b, _p, _l = _completed_sale(conn)
        op, manager = new_uuid(), new_uuid()

        def _reverse():
            return ReverseSaleUseCase(_allow_all()).execute(
                conn, sale_id=sale_id, reason="venta duplicada", actor_user_id=cashier,
                authorizer_user_id=manager, operation_id=op)

        first, again = _reverse(), _reverse()

        assert first.success and again.success, (first.message, again.message)
        assert again.data.get("replayed") is True
        assert SaleRepository(conn).get(sale_id).status is SaleStatus.REVERSED
        assert len(_events(conn, SaleEvents.REVERSED)) == 1


@pytest.mark.parametrize("replayed, opens", [(True, 0), (False, 1)])
def test_a_replayed_checkout_does_not_open_the_drawer_again(monkeypatch, replayed, opens):
    """El cajón se abrió con el cobro original; la repetición no lo vuelve a abrir."""
    from types import SimpleNamespace

    from backend.infrastructure.hardware import cash_drawer_gateway
    from frontend.desktop.modules.sales_pos.composition import _open_drawer_after_cash_sale

    opened = []

    class _Gateway:
        def __init__(self, *args, **kwargs):
            opened.append(kwargs)
            raise RuntimeError("sin hardware en la prueba")

    monkeypatch.setattr(cash_drawer_gateway, "PrinterKickCashDrawerGateway", _Gateway)
    result = SimpleNamespace(success=True, data={"replayed": replayed})
    wrapped = _open_drawer_after_cash_sale(lambda **kw: result, connection=None,
                                           session_context=SimpleNamespace())

    assert wrapped(sale_id="s", actor_user_id="u") is result
    assert len(opened) == opens
