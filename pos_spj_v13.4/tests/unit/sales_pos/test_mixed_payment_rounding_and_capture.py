"""SDLC-PAY-016 — suma de pagos = total con redondeo Decimal explícito, captura
sin float y elegibilidad de puntos por componente del pago mixto."""
from __future__ import annotations

import os
import sys
from decimal import Decimal

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from backend.domain.loyalty.policies.accrual_policy import (  # noqa: E402
    AccrualSettings,
    LoyaltyAccrualPolicy,
)
from backend.domain.sales.exceptions import SalePaymentIncompleteError  # noqa: E402
from backend.domain.sales.policies.payment_policy import SalePaymentPolicy  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from PyQt5.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def test_pagado_igual_al_total_en_centavos_cubre_la_venta():
    # Un total con más de dos decimales (peso × precio) se cubre al centavo.
    SalePaymentPolicy.ensure_fully_paid(total_paid=Decimal("123.27"),
                                        sale_total=Decimal("123.2749"))
    SalePaymentPolicy.ensure_fully_paid(total_paid=Decimal("200.00") + Decimal("300.00"),
                                        sale_total=Decimal("500"))


def test_un_centavo_menos_no_cubre():
    with pytest.raises(SalePaymentIncompleteError):
        SalePaymentPolicy.ensure_fully_paid(total_paid=Decimal("499.99"),
                                            sale_total=Decimal("500.00"))
    with pytest.raises(SalePaymentIncompleteError):
        SalePaymentPolicy.ensure_fully_paid(total_paid=Decimal("123.27"),
                                            sale_total=Decimal("123.275"))


def test_money_input_lee_el_texto_sin_pasar_por_float(qapp, monkeypatch):
    from frontend.desktop.components.money_input import MoneyInput

    campo = MoneyInput()
    campo.setValue(1234.5)
    assert campo.decimal_value() == Decimal("1234.50")
    assert str(campo.decimal_value()) == "1234.50"

    # El valor sale del texto mostrado, no de `value()` (un float).
    monkeypatch.setattr(campo, "value", lambda: 0.30000000000000004)
    campo.lineEdit().setText("$ 0.30")
    assert campo.decimal_value() == Decimal("0.30")


def test_puntos_por_componente_del_pago_mixto():
    s = AccrualSettings()
    base = LoyaltyAccrualPolicy.eligible_amount
    assert base(total=Decimal("500"), settings=s, payments=[
        {"method": "CASH", "amount": "200"}, {"method": "MERCADO_PAGO", "amount": "300"},
    ]) == Decimal("500")
    assert base(total=Decimal("500"), settings=s, payments=[
        {"method": "VOUCHER", "amount": "200"}, {"method": "MERCADO_PAGO", "amount": "300"},
    ]) == Decimal("300")
    assert base(total=Decimal("500"), settings=s, payments=[
        {"method": "CREDIT", "amount": "200"}, {"method": "MERCADO_PAGO", "amount": "300"},
    ]) == Decimal("300")
