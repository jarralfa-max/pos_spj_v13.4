"""SDLC-SALES-002 — los importes de una venta se expresan en centavos.

Antes `quantity*unit_price` no se redondeaba: una lectura de báscula en LB
(× 0.45359237) dejaba totales como 111.0265… que un pago con tarjeta no podía
igualar, y Finanzas (que redondea cada campo por separado y valida
`bruto - descuento == neto`) podía rechazar el evento cerca del medio centavo.

Regla (decisión del responsable 2026-11-02): POR LÍNEA, HALF_UP. Cada línea se
redondea a centavos; los totales son la suma de importes ya en centavos.
"""

from __future__ import annotations

from decimal import Decimal

from backend.application.sales.integrations.finance_translator import (
    sale_completed_to_finance,
)
from backend.domain.sales.entities import SaleLine
from backend.domain.sales.services.sale_totals_service import SaleTotalsService
from backend.domain.sales.value_objects.quantity import Quantity
from backend.shared.ids import new_uuid

_LB = Decimal("0.45359237")


def _line(qty, price) -> SaleLine:
    return SaleLine.create(sale_id=new_uuid(), product_id=new_uuid(),
                           quantity=Quantity(Decimal(qty)), unit_price=Decimal(price))


def _cents(value: Decimal) -> bool:
    return value == value.quantize(Decimal("0.01"))


def test_peso_en_libras_da_importe_de_linea_en_centavos():
    linea = _line(Decimal("1.37") * _LB, "244.77")        # 0.6214215469 kg
    assert linea.line_total == Decimal("152.11")           # 152.1053... → HALF_UP
    totales = SaleTotalsService.calculate([linea])
    assert totales.gross_subtotal == Decimal("152.11")
    assert _cents(totales.total)


def test_medio_centavo_redondea_hacia_arriba_por_linea():
    a = _line("1.5", "0.03")                                # 0.045 → 0.05
    b = _line("1.5", "0.03")
    assert a.line_total == Decimal("0.05")
    # Por línea: 0.05 + 0.05 = 0.10 (sobre el total serían 0.09).
    assert SaleTotalsService.calculate([a, b]).total == Decimal("0.10")


def test_la_suma_de_lineas_es_el_total():
    lineas = [_line(Decimal("0.731") * _LB, "189.90"), _line("2.337", "99.99"),
              _line("1", "15.50")]
    totales = SaleTotalsService.calculate(lineas)
    assert totales.total == sum((l.line_total for l in lineas), Decimal("0"))
    assert _cents(totales.total)


def test_descuentos_en_el_borde_del_medio_centavo_quedan_en_centavos():
    linea = _line("1", "10.00")
    linea.apply_discount(Decimal("0.005"))
    assert linea.discount_total == Decimal("0.01")
    totales = SaleTotalsService.calculate([linea], sale_level_discount=Decimal("1.115"))
    assert totales.discount_total == Decimal("1.13")        # 0.01 + 1.12
    assert totales.total == Decimal("8.87")
    assert _cents(totales.total)


def test_el_evento_cuadra_con_lo_que_finanzas_valida():
    linea = _line(Decimal("2.15") * _LB, "167.43")
    linea.apply_discount(Decimal("3.335"))
    totales = SaleTotalsService.calculate([linea], sale_level_discount=Decimal("0.725"))
    sobre = {"event_id": new_uuid(), "payload": {
        "sale_id": new_uuid(), "total": str(totales.total),
        "discount_total": str(totales.discount_total),
        "payments": [{"method": "CARD", "amount": str(totales.total)}]}}
    fin = sale_completed_to_finance(sobre)
    bruto, desc, neto = (Decimal(fin[k]) for k in ("gross_total", "discount_total",
                                                    "net_total"))
    assert all(_cents(v) for v in (bruto, desc, neto))
    assert bruto - desc == neto
    assert sum(Decimal(s["amount"]) for s in fin["settlements"]) == neto
