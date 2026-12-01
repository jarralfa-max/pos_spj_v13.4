"""SDLC-SALES-001 — una falla del motor de precios ya no cobra el catálogo en silencio.

Decisión del responsable (2026-11-02, C-05): ante falla del motor, el precio de
catálogo sólo con autorización. "Sin precio configurado" no es una falla: sigue
yendo al catálogo como hasta hoy (lo fija SDLC-CORE-012).
"""
from __future__ import annotations

import json
import sqlite3
from decimal import Decimal

import pytest

from backend.application.sales.authorization import SalesAuthorizationPolicy
from backend.application.sales.permissions import SalesPermissions
from backend.application.sales.pricing_resolution import (
    SalePricePreviewService,
    resolve_sale_price,
)
from backend.application.sales.use_cases.cart_use_cases import (
    AddSaleLineUseCase,
    AssignCustomerToSaleUseCase,
    StartSaleUseCase,
    UpdateSaleLineQuantityUseCase,
)
from backend.domain.sales.events import SaleEvents
from backend.domain.sales.exceptions import PricingEngineFailedError
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from backend.infrastructure.db.schema.pricing_schema import create_pricing_schema
from backend.infrastructure.db.schema.sales_schema import create_sales_schema
from backend.infrastructure.integrations.sales_pricing_client import SalesPricingClient
from backend.shared.ids import new_uuid


class _Motor:
    def __init__(self, *, price=None, error=None) -> None:
        self.price, self.error = price, error

    def effective_price(self, product_id, **kwargs):
        if self.error is not None:
            raise self.error
        return self.price


class _Checker:
    """Concede todo salvo `PRICE_OVERRIDE` a quien no esté en `managers`."""

    def __init__(self, managers=()) -> None:
        self._managers = set(managers)

    def has_permission(self, user_id, permission_code):
        if permission_code == SalesPermissions.PRICE_OVERRIDE:
            return user_id in self._managers
        return True

    def can_access_branch(self, user_id, branch_id):
        return True


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_sales_schema(c)
    create_pricing_schema(c)
    c.commit()
    yield c
    c.close()


CASHIER, MANAGER = new_uuid(), new_uuid()


def _auth():
    return SalesAuthorizationPolicy(_Checker(managers={MANAGER}))


def _sale(conn):
    return StartSaleUseCase(_auth()).execute(
        conn, branch_id=new_uuid(), cashier_user_id=CASHIER, operation_id=new_uuid(),
        actor_user_id=CASHIER).entity_id


def _add(conn, sale_id, motor, **kwargs):
    return AddSaleLineUseCase(_auth(), pricing=motor).execute(
        conn, sale_id=sale_id, product_id=kwargs.pop("product_id", new_uuid()),
        quantity=Decimal("2"), unit_price=Decimal("50.00"), actor_user_id=CASHIER,
        operation_id=new_uuid(), **kwargs)


def _line_events(conn):
    return [json.loads(r["payload_json"]) for r in conn.execute(
        "SELECT payload_json FROM sales_outbox WHERE event_name=?",
        (SaleEvents.LINE_ADDED,))]


# ── resolución ──────────────────────────────────────────────────────────────
def test_an_engine_failure_is_not_the_same_as_no_price():
    with pytest.raises(PricingEngineFailedError):
        resolve_sale_price(_Motor(error=RuntimeError("motor caído")), branch_id="b",
                           customer_id=None, product_id="p", quantity=Decimal("1"))
    assert resolve_sale_price(_Motor(price=None), branch_id="b", customer_id=None,
                              product_id="p", quantity=Decimal("1")) is None


def test_the_real_pricing_client_failure_reaches_sales(conn):
    conn.execute("ALTER TABLE price_list RENAME TO price_list_broken")
    with pytest.raises(PricingEngineFailedError):
        resolve_sale_price(SalesPricingClient(conn), branch_id="b", customer_id=None,
                           product_id="p", quantity=Decimal("1"))


# ── agregar línea ───────────────────────────────────────────────────────────
def test_without_authorization_the_line_is_not_added(conn):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _Motor(error=RuntimeError("motor caído")))

    assert not result.success and result.error_code == "PRICING_ENGINE_FAILED"
    assert SaleRepository(conn).get(sale_id).lines == []
    assert _line_events(conn) == []


def test_a_manager_authorizes_the_catalog_price_and_it_is_traced(conn):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _Motor(error=RuntimeError("motor caído")),
                  authorizer_user_id=MANAGER, reason="Precios sin servicio")

    assert result.success, result.message
    line = SaleRepository(conn).get(sale_id).lines[0]
    assert line.unit_price == Decimal("50.00")
    assert line.product_snapshot["price_source"] == "CATALOG_AUTHORIZED"
    assert line.product_snapshot["price_authorized_by"] == MANAGER
    assert line.product_snapshot["price_authorization_reason"] == "Precios sin servicio"
    [event] = [e["payload"] for e in _line_events(conn)]
    assert event["authorized_by"] == MANAGER and event["reason"] == "Precios sin servicio"
    assert event["price_source"] == "CATALOG_AUTHORIZED"


@pytest.mark.parametrize("authorizer, reason, code", [
    (CASHIER, "motivo", "SEGREGATION_OF_DUTIES"),        # el mismo cajero
    ("otro-sin-permiso", "motivo", "PERMISSION_DENIED"),
    (MANAGER, "  ", "PRICING_ENGINE_FAILED"),            # sin motivo
])
def test_an_invalid_authorization_adds_nothing(conn, authorizer, reason, code):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _Motor(error=RuntimeError("motor caído")),
                  authorizer_user_id=authorizer, reason=reason)

    assert not result.success and result.error_code == code, result.message
    assert SaleRepository(conn).get(sale_id).lines == []


def test_an_authorization_is_not_needed_when_the_engine_answers(conn):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _Motor(price=Decimal("44.00")))
    assert result.success
    assert SaleRepository(conn).get(sale_id).lines[0].unit_price == Decimal("44.00")


# ── volver a pedir precio ───────────────────────────────────────────────────
def _priced_line(conn):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _Motor(price=Decimal("44.00")))
    assert result.success
    return sale_id, result.data["line_id"]


def test_a_quantity_change_with_a_failed_engine_changes_nothing(conn):
    sale_id, line_id = _priced_line(conn)
    result = UpdateSaleLineQuantityUseCase(
        _auth(), pricing=_Motor(error=RuntimeError("motor caído"))).execute(
        conn, sale_id=sale_id, line_id=line_id, quantity=Decimal("5"),
        actor_user_id=CASHIER, operation_id=new_uuid())

    assert not result.success and result.error_code == "PRICING_ENGINE_FAILED"
    line = SaleRepository(conn).get(sale_id).lines[0]
    assert line.quantity.value == Decimal("2") and line.unit_price == Decimal("44.00")


def test_a_customer_change_with_a_failed_engine_changes_nothing(conn, monkeypatch):
    from backend.infrastructure.integrations import sales_customer_client as module
    monkeypatch.setattr(module.SalesCustomerClient, "exists", lambda self, cid: True)
    sale_id, _line_id = _priced_line(conn)
    result = AssignCustomerToSaleUseCase(
        _auth(), pricing=_Motor(error=RuntimeError("motor caído"))).execute(
        conn, sale_id=sale_id, customer_id=new_uuid(), actor_user_id=CASHIER,
        operation_id=new_uuid())

    assert not result.success and result.error_code == "PRICING_ENGINE_FAILED"
    sale = SaleRepository(conn).get(sale_id)
    assert sale.customer_id is None and sale.lines[0].unit_price == Decimal("44.00")


def test_the_preview_never_raises_into_the_screen(conn):
    sale_id = _sale(conn)
    preview = SalePricePreviewService(conn, _Motor(error=RuntimeError("motor caído")), _auth())
    assert preview.price(sale_id=sale_id, product_id="p", quantity=Decimal("1"),
                         requester_user_id=CASHIER) is None



# ── precio bajo el mínimo al agregar (decisión del responsable 2026-11-16) ──
class _MotorConMinimo(_Motor):
    def __init__(self, *, price, minimum) -> None:
        super().__init__(price=price)
        self.minimum = minimum

    def minimum_price(self, product_id, **kwargs):
        return self.minimum


def test_a_price_below_the_minimum_is_not_added_without_authorization(conn):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _MotorConMinimo(price=Decimal("8"), minimum=Decimal("9")))

    assert not result.success and result.error_code == "BELOW_MINIMUM", result.message
    assert SaleRepository(conn).get(sale_id).lines == []


def test_a_manager_authorizes_a_price_below_the_minimum_and_it_is_traced(conn):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _MotorConMinimo(price=Decimal("8"), minimum=Decimal("9")),
                  authorizer_user_id=MANAGER, reason="Cliente mayorista")

    assert result.success, result.message
    line = SaleRepository(conn).get(sale_id).lines[0]
    assert line.unit_price == Decimal("8")
    assert line.product_snapshot["price_authorized_by"] == MANAGER
    assert line.product_snapshot["price_authorization_reason"] == "Cliente mayorista"
    assert line.product_snapshot["below_minimum"] == "9"
    [event] = [e["payload"] for e in _line_events(conn)]
    assert event["authorized_by"] == MANAGER and event["below_minimum"] == "9"


@pytest.mark.parametrize("authorizer, reason, code", [
    (CASHIER, "motivo", "SEGREGATION_OF_DUTIES"),
    ("otro-sin-permiso", "motivo", "PERMISSION_DENIED"),
    (MANAGER, " ", "BELOW_MINIMUM"),
])
def test_an_invalid_below_minimum_authorization_adds_nothing(conn, authorizer, reason, code):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _MotorConMinimo(price=Decimal("8"), minimum=Decimal("9")),
                  authorizer_user_id=authorizer, reason=reason)
    assert not result.success and result.error_code == code, result.message
    assert SaleRepository(conn).get(sale_id).lines == []


@pytest.mark.parametrize("minimum", [None, Decimal("8")])
def test_at_or_without_a_minimum_no_authorization_is_needed(conn, minimum):
    sale_id = _sale(conn)
    result = _add(conn, sale_id, _MotorConMinimo(price=Decimal("8"), minimum=minimum))
    assert result.success, result.message
