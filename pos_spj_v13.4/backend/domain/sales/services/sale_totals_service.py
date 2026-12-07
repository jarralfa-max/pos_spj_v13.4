"""SaleTotalsService — the single place that computes a Sale's `SaleTotals`
(master prompt §27, §8.2). Sale never sums its own lines inline; every
mutation that changes money re-derives totals through here, so
subtotal/discount/tax/total can never be computed two different ways in two
different places (the exact duplication master prompt §73 forbids: "Una sola
evaluación de precios").
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Iterable

from backend.domain.sales.value_objects.money import to_cents
from backend.domain.sales.value_objects.sale_totals import SaleTotals

if TYPE_CHECKING:
    from backend.domain.sales.entities import SaleLine


class SaleTotalsService:
    @staticmethod
    def calculate(
        lines: Iterable["SaleLine"],
        *,
        sale_level_discount: Decimal = Decimal("0"),
        promotion_total: Decimal = Decimal("0"),
        coupon_total: Decimal = Decimal("0"),
        loyalty_total: Decimal = Decimal("0"),
        rounding_adjustment: Decimal = Decimal("0"),
    ) -> SaleTotals:
        # SDLC-SALES-002: centavos POR LÍNEA, HALF_UP (decisión 2026-11-02).
        # Cada importe entra ya al centavo, así que el total lo está por
        # construcción y `bruto - descuento == neto` cuadra en Finanzas.
        lines = list(lines)
        gross_subtotal = sum((line.gross_amount for line in lines), Decimal("0"))
        line_discount_total = sum((to_cents(line.discount_total) for line in lines),
                                  Decimal("0"))
        tax_total = sum((to_cents(line.tax_total) for line in lines), Decimal("0"))
        sale_level_discount = to_cents(sale_level_discount)
        promotion_total = to_cents(promotion_total)
        coupon_total = to_cents(coupon_total)
        loyalty_total = to_cents(loyalty_total)
        rounding_adjustment = to_cents(rounding_adjustment)
        discount_total = line_discount_total + sale_level_discount

        total = (
            gross_subtotal - discount_total - promotion_total - coupon_total
            - loyalty_total + tax_total + rounding_adjustment
        )
        return SaleTotals(
            gross_subtotal=gross_subtotal,
            discount_total=discount_total,
            promotion_total=promotion_total,
            coupon_total=coupon_total,
            loyalty_total=loyalty_total,
            tax_total=tax_total,
            rounding_adjustment=rounding_adjustment,
            total=total,
        )
