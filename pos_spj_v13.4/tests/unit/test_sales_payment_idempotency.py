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


# ── caso de uso: repetición, conflicto, anulado, vale ──────────────────────

from backend.application.sales.authorization import (  # noqa: E402
    AllowAllSalesPermissionCheckerForTests,
    SalesAuthorizationPolicy,
)
from backend.application.sales.use_cases.payment_use_cases import (  # noqa: E402
    RecordSalePaymentUseCase,
)
from backend.domain.sales.events import SaleEvents  # noqa: E402


def _use_case():
    return RecordSalePaymentUseCase(
        SalesAuthorizationPolicy(AllowAllSalesPermissionCheckerForTests()))


def _stored(conn, total="100.00"):
    sale = _sale_in_checkout(total)
    SaleRepository(conn).save(sale)
    conn.commit()
    return sale


def _pay(conn, sale_id, *, op, method="CARD", amount="40", reference=None, actor=None):
    if reference is None and method in ("CARD", "TRANSFER", "MERCADO_PAGO"):
        # SDLC-PAY-002: estos métodos exigen referencia única; una por intento.
        reference = "AUT-" + op.replace("-", "")[-12:]
    return _use_case().execute(conn, sale_id=sale_id, method=method, amount=Decimal(amount),
                               actor_user_id=actor or new_uuid(), operation_id=op,
                               reference=reference)


def _payment_events(conn):
    return [json.loads(r["payload_json"]) for r in conn.execute(
        "SELECT payload_json FROM sales_outbox WHERE event_name=?",
        (SaleEvents.PAYMENT_RECORDED,))]


class TestRecordSalePaymentReplay:
    def test_the_same_operation_returns_the_original_payment_without_new_effects(self, conn):
        sale = _stored(conn)
        op = new_uuid()

        first = _pay(conn, sale.id, op=op)
        again = _pay(conn, sale.id, op=op)

        assert first.success and again.success, (first.message, again.message)
        assert again.data["replayed"] is True and again.data["voided"] is False
        assert again.data["payment_id"] == first.data["payment_id"]
        rows = conn.execute("SELECT operation_id FROM sale_payments WHERE sale_id=?",
                            (sale.id,)).fetchall()
        assert [r["operation_id"] for r in rows] == [op]
        assert len(_payment_events(conn)) == 1
        assert [p.id for p in again.data["sale"].payments] == [first.data["payment_id"]]

    @pytest.mark.parametrize("change", ["amount", "method", "sale"])
    def test_the_same_key_for_a_different_payment_is_a_conflict(self, conn, change):
        sale, other = _stored(conn), _stored(conn)
        op = new_uuid()
        assert _pay(conn, sale.id, op=op).success

        kwargs = {"amount": {"amount": "41"}, "method": {"method": "TRANSFER"},
                  "sale": {}}[change]
        target = other.id if change == "sale" else sale.id
        result = _pay(conn, target, op=op, **kwargs)

        assert not result.success and result.error_code == "IDEMPOTENCY_CONFLICT"
        assert conn.execute("SELECT COUNT(*) FROM sale_payments").fetchone()[0] == 1
        assert len(_payment_events(conn)) == 1

    def test_repeating_a_voided_payment_does_not_record_it_again(self, conn):
        sale = _stored(conn)
        op, cashier = new_uuid(), new_uuid()
        first = _pay(conn, sale.id, op=op, actor=cashier)
        repo = SaleRepository(conn)
        stored = repo.get(sale.id)
        stored.void_payment(first.data["payment_id"], reason="otra forma de pago",
                            voided_by_user_id=cashier)
        repo.save(stored)
        conn.commit()

        again = _pay(conn, sale.id, op=op, actor=cashier)

        assert again.success and again.data["replayed"] and again.data["voided"]
        assert repo.get(sale.id).payments == []
        assert conn.execute("SELECT COUNT(*) FROM sale_payments").fetchone()[0] == 0

    def test_a_repeated_voucher_payment_does_not_reserve_the_voucher_twice(
            self, conn, monkeypatch):
        from backend.infrastructure.integrations import sales_instruments_client as module

        reservations = []

        def reserve(self, *, sale, code, amount, actor_user_id):
            reservations.append(code)
            return {"approved": True, "amount": Decimal("30"), "instrument_type": "VOUCHER",
                    "voucher_instance_id": "inst-1", "reservation_id": "res-1",
                    "reason": ""}

        monkeypatch.setattr(module.SalesInstrumentsClient, "reserve_voucher", reserve)
        sale = _stored(conn)
        op = new_uuid()

        first = _pay(conn, sale.id, op=op, method="VOUCHER", amount="50", reference="VALE-1")
        again = _pay(conn, sale.id, op=op, method="VOUCHER", amount="50", reference="VALE-1")

        assert first.success and again.success and again.data["replayed"]
        assert reservations == ["VALE-1"]
        assert conn.execute("SELECT COUNT(*) FROM sale_payments").fetchone()[0] == 1

    def test_different_operations_are_different_payments(self, conn):
        sale = _stored(conn)
        assert _pay(conn, sale.id, op=new_uuid()).success
        assert _pay(conn, sale.id, op=new_uuid()).success
        assert conn.execute("SELECT COUNT(*) FROM sale_payments").fetchone()[0] == 2


class _DenyMethods(AllowAllSalesPermissionCheckerForTests):
    def __init__(self, denied):
        self._denied = set(denied)

    def has_permission(self, user_id, permission_code):
        return permission_code not in self._denied


class TestReplayKeepsTheRules:
    def test_a_replay_still_requires_the_method_permission(self, conn):
        from backend.application.sales.permissions import SalesPermissions

        sale = _stored(conn)
        op = new_uuid()
        assert _pay(conn, sale.id, op=op).success

        denied = RecordSalePaymentUseCase(SalesAuthorizationPolicy(
            _DenyMethods({SalesPermissions.PAYMENT_CARD}))).execute(
            conn, sale_id=sale.id, method="CARD", amount=Decimal("40"),
            actor_user_id=new_uuid(), operation_id=op)

        assert not denied.success and denied.error_code == "PERMISSION_DENIED"
        assert "replayed" not in denied.data

    def test_a_replayed_credit_payment_does_not_register_a_second_charge(
            self, conn, monkeypatch):
        from backend.infrastructure.integrations.sales_credit_client import SalesCreditClient

        charges = []
        monkeypatch.setattr(SalesCreditClient, "validate", lambda self, **kw: (True, ""))
        monkeypatch.setattr(SalesCreditClient, "register",
                            lambda self, **kw: charges.append(kw["payment_id"]))
        sale = _sale_in_checkout()
        sale.customer_id = new_uuid()
        SaleRepository(conn).save(sale)
        conn.commit()
        op = new_uuid()

        first = _pay(conn, sale.id, op=op, method="CREDIT", amount="100")
        again = _pay(conn, sale.id, op=op, method="CREDIT", amount="100")

        assert first.success and again.success and again.data["replayed"]
        assert charges == [first.data["payment_id"]]
