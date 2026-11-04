"""SDLC-ARQ-IDEM-001 — el `operation_id` del pago: persistencia y repetición."""
from __future__ import annotations

import json
import sqlite3
from decimal import Decimal

import pytest

from backend.domain.sales.entities import Sale
from backend.domain.sales.enums import PaymentMethod
from backend.domain.sales.value_objects.quantity import Quantity
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from backend.infrastructure.db.schema.sales_schema import create_sales_schema
from backend.shared.ids import new_uuid


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_sales_schema(c)
    c.commit()
    yield c
    c.close()


def _sale_in_checkout(total="100.00", *, branch_id=None, cashier=None):
    sale = Sale.start(branch_id=branch_id or new_uuid(), cashier_user_id=cashier or new_uuid(),
                      operation_id=new_uuid())
    sale.add_line(product_id=new_uuid(), quantity=Quantity(Decimal("1")),
                  unit_price=Decimal(total))
    sale.begin_checkout()
    return sale


# ── dominio + repositorio ────────────────────────────────────────────────

class TestPaymentOperationIdPersistence:
    def test_the_operation_id_round_trips(self, conn):
        sale = _sale_in_checkout()
        op = new_uuid()
        payment = sale.record_payment(method=PaymentMethod.CARD, amount=Decimal("40"),
                                      captured_by_user_id=new_uuid(), operation_id=op)
        repo = SaleRepository(conn)
        repo.save(sale)

        assert repo.get(sale.id).payments[0].operation_id == op
        found = repo.find_payment_by_operation_id(op)
        assert found == {"sale_id": sale.id, "payment_id": payment.id,
                         "method": PaymentMethod.CARD, "amount": Decimal("40"),
                         "voided": False}

    def test_an_unknown_operation_id_is_not_found(self, conn):
        assert SaleRepository(conn).find_payment_by_operation_id(new_uuid()) is None

    def test_a_voided_payment_keeps_its_operation_id(self, conn):
        sale = _sale_in_checkout()
        op, cashier = new_uuid(), new_uuid()
        payment = sale.record_payment(method=PaymentMethod.CASH, amount=Decimal("40"),
                                      captured_by_user_id=cashier, operation_id=op)
        sale.void_payment(payment.id, reason="cliente cambió de forma de pago",
                          voided_by_user_id=cashier)
        repo = SaleRepository(conn)
        repo.save(sale)

        assert repo.get(sale.id).voided_payments[0].operation_id == op
        assert repo.find_payment_by_operation_id(op)["voided"] is True

    def test_a_non_uuidv7_operation_id_is_rejected_by_the_domain(self):
        sale = _sale_in_checkout()
        with pytest.raises(Exception):
            sale.record_payment(method=PaymentMethod.CASH, amount=Decimal("1"),
                                captured_by_user_id=new_uuid(), operation_id="clic-1")

    def test_payments_without_operation_id_still_persist(self, conn):
        sale = _sale_in_checkout()
        sale.record_payment(method=PaymentMethod.CASH, amount=Decimal("100"),
                            captured_by_user_id=new_uuid())
        repo = SaleRepository(conn)
        repo.save(sale)
        assert repo.get(sale.id).payments[0].operation_id is None
