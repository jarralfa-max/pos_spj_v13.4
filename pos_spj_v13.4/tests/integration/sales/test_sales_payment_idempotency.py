"""SDLC-ARQ-IDEM-001 — un pago repetido con el mismo `operation_id` es UN pago.

MEDIDO ANTES DEL CAMBIO (2026-11-04, rama base 1c4786a7): el presentador del POS
generaba un `operation_id` nuevo por llamada y `RecordSalePaymentUseCase` no lo
consultaba; dos envíos del mismo pago (doble clic, reintento tras lentitud)
dejaban dos filas en `sale_payments`, y el cobro llevaba ambas a Caja y a
Finanzas. Las pruebas pasan por la composición REAL del POS
(`build_sales_pos_presenter`) con el bus local de
`test_sales_checkout_settles_everything`.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.shared.ids import new_uuid
from frontend.desktop.modules.sales_pos.composition import build_sales_pos_presenter
from tests.integration._pos_ready import open_cash_shift, stock_product
from tests.integration.test_sales_checkout_settles_everything import (  # noqa: F401 (fixtures)
    _Cajero,
    _almacen,
    _precio_y_costo,
    bus,
    conn,
)


@pytest.fixture
def mostrador(conn, bus):
    branch = new_uuid()
    wh = _almacen(conn, branch)
    pollo = new_uuid()
    _precio_y_costo(conn, pollo)
    stock_product(conn, product_id=pollo, branch_id=branch, quantity="10", warehouse_id=wh)
    cajero = _Cajero(branch)
    open_cash_shift(conn, branch_id=branch, cashier_user_id=cajero.user_id)
    return build_sales_pos_presenter(conn, session_context=cajero), pollo, cajero


def _en_cobro(presenter, producto, cantidad="2"):
    sid = presenter.start_sale().entity_id
    assert presenter.add_line(sale_id=sid, product_id=producto, quantity=Decimal(cantidad),
                              unit_price=Decimal("1"), product_snapshot={"name": "Pollo"}).success
    assert presenter.begin_checkout(sale_id=sid).success
    return sid


def _enviar_pago(presenter, cajero, *, sale_id, method, amount, operation_id, reference=None):
    """El manejador cableado de `record_payment`, tal como lo invoca el presentador."""
    return presenter.command_handler("record_payment")(
        sale_id=sale_id, method=method, amount=Decimal(amount), actor_user_id=cajero.user_id,
        operation_id=operation_id, reference=reference)


def _pagos(conn, sale_id):
    return [(r["method"], Decimal(r["amount"])) for r in conn.execute(
        "SELECT method, amount FROM sale_payments WHERE sale_id=? ORDER BY captured_at, method",
        (sale_id,))]


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="SDLC-ARQ-IDEM-001: hoy el mismo operation_id registra dos pagos")
def test_el_mismo_operation_id_registra_un_solo_pago(conn, mostrador):
    presenter, pollo, cajero = mostrador
    sid = _en_cobro(presenter, pollo)
    op = new_uuid()

    primero = _enviar_pago(presenter, cajero, sale_id=sid, method="CARD", amount="100",
                           operation_id=op, reference="AUT-1")
    segundo = _enviar_pago(presenter, cajero, sale_id=sid, method="CARD", amount="100",
                           operation_id=op, reference="AUT-1")

    assert primero.success and segundo.success
    assert _pagos(conn, sid) == [("CARD", Decimal("100"))]


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="SDLC-ARQ-IDEM-001: hoy el pago repetido llega a Caja y Finanzas")
def test_pago_repetido_y_cobro_dejan_un_movimiento_de_caja_y_un_asiento(conn, mostrador):
    presenter, pollo, cajero = mostrador
    sid = _en_cobro(presenter, pollo)          # 2 × $100
    tarjeta, efectivo = new_uuid(), new_uuid()
    for _ in range(2):                          # doble clic sobre la línea de tarjeta
        _enviar_pago(presenter, cajero, sale_id=sid, method="CARD", amount="100",
                     operation_id=tarjeta, reference="AUT-1")
    assert _enviar_pago(presenter, cajero, sale_id=sid, method="CASH", amount="100",
                        operation_id=efectivo).success

    assert presenter.checkout_sale(sale_id=sid).success

    assert sorted(_pagos(conn, sid)) == [("CARD", Decimal("100")), ("CASH", Decimal("100"))]
    caja = [(r["movement_type"], Decimal(r["amount"])) for r in conn.execute(
        "SELECT movement_type, amount FROM cash_ledger_entries WHERE movement_type='CASH_SALE'")]
    assert caja == [("CASH_SALE", Decimal("100"))]
    ventas = conn.execute(
        "SELECT id FROM journal_entries WHERE description LIKE 'Venta%'").fetchall()
    assert len(ventas) == 1
    lineas = conn.execute("SELECT debit_amount, credit_amount FROM journal_lines"
                          " WHERE journal_entry_id=?", (ventas[0]["id"],)).fetchall()
    debe = sum(Decimal(l["debit_amount"] or "0") for l in lineas)
    haber = sum(Decimal(l["credit_amount"] or "0") for l in lineas)
    assert debe == haber == Decimal("200")
