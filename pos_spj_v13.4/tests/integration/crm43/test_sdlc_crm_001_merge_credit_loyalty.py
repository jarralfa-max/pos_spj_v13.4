"""SDLC-CRM-001 — la fusión de clientes mueve crédito y lealtad por los casos de
uso de SUS contextos, no cierra un crédito con saldo y no deja puntos huérfanos.

Base con todas las migraciones y el presentador real (ver ``conftest``).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from backend.domain.loyalty.entities.loyalty_account import LoyaltyAccount
from backend.domain.loyalty.entities.loyalty_transaction import LoyaltyTransaction
from backend.domain.loyalty.enums import AccountStatus, TransactionType
from backend.domain.loyalty.policies.balance_policy import LoyaltyBalancePolicy
from backend.infrastructure.db.repositories.loyalty.unit_of_work import LoyaltyUnitOfWork
from backend.shared.ids import new_uuid
from tests.integration.crm43.conftest import new_customer, presenter_for

_ROOT = Path(__file__).resolve().parents[3]


def _merge(owner, other_owner, master, merged):
    record = owner.run("propose_merge", master_customer_id=master,
                       merged_customer_id=merged, reason="duplicado").entity_id
    return other_owner.run("execute_merge", merge_record_id=record, reason="confirmado")


def _account_with_points(conn, customer_id, *lots):
    """Cuenta de fidelidad con acumulaciones ``(puntos, expira)``."""
    with LoyaltyUnitOfWork(conn) as uow:
        account = LoyaltyAccount.create(customer_id)
        uow.accounts.save(account)
        for points, expires_at in lots:
            uow.transactions.save(LoyaltyTransaction.earn(
                loyalty_account_id=account.id, points_amount=Decimal(points),
                operation_id=new_uuid(), source_module="sales",
                source_document_id=new_uuid(), expires_at=expires_at,
                point_value=Decimal("0.10")))
    return account.id


def _balance_of(conn, customer_id) -> Decimal:
    uow = LoyaltyUnitOfWork(conn)
    account = uow.accounts.get_by_customer_id(customer_id)
    assert account is not None, f"{customer_id} no tiene cuenta de fidelidad"
    return LoyaltyBalancePolicy.balance(uow.transactions.list_for_account(account.id))


def _credit_profile(conn, customer_id, status="AUTHORIZED", limit="2000"):
    conn.execute(
        "INSERT INTO customer_credit_profiles (id, customer_id, status, credit_limit,"
        " payment_terms_days, risk_level, version, created_at, updated_at)"
        " VALUES (?,?,?,?,15,'MEDIUM',1,'2026-01-01','2026-01-01')",
        (new_uuid(), customer_id, status, limit))
    conn.commit()


def _people(conn):
    owner, _ = presenter_for(conn, "system_owner")
    other_owner, _ = presenter_for(conn, "system_owner")
    master = new_customer(owner, "Carnes Robles")
    merged = new_customer(owner, "Carnes Robles SA", allow_duplicate=True)
    return owner, other_owner, master, merged


class TestLoyalty:
    def test_survivor_without_account_inherits_the_merged_account(self, conn):
        owner, other_owner, master, merged = _people(conn)
        _account_with_points(conn, merged, ("100", None))
        assert _merge(owner, other_owner, master, merged).success
        assert _balance_of(conn, master) == Decimal("100")

    def test_both_accounts_add_up_and_the_merged_one_is_closed(self, conn):
        owner, other_owner, master, merged = _people(conn)
        expira = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds")
        _account_with_points(conn, merged, ("100", expira), ("40", None))
        _account_with_points(conn, master, ("50", None))
        assert _merge(owner, other_owner, master, merged).success

        assert _balance_of(conn, master) == Decimal("190")
        assert _balance_of(conn, merged) == Decimal("0")
        uow = LoyaltyUnitOfWork(conn)
        assert uow.accounts.get_by_customer_id(merged).status is AccountStatus.CLOSED
        llegadas = [t for t in uow.transactions.list_for_account(
            uow.accounts.get_by_customer_id(master).id)
            if t.transaction_type is TransactionType.TRANSFER_IN]
        # Cada acumulación llega con SU vencimiento y SU valor del punto.
        assert sorted((str(t.points_amount), t.expires_at) for t in llegadas) == \
            sorted([("100", expira), ("40", None)])
        assert {t.point_value for t in llegadas} == {Decimal("0.10")}

    def test_partially_redeemed_points_move_only_what_is_left(self, conn):
        owner, other_owner, master, merged = _people(conn)
        account = _account_with_points(conn, merged, ("100", None))
        with LoyaltyUnitOfWork(conn) as uow:
            uow.transactions.save(LoyaltyTransaction.redeem(
                loyalty_account_id=account, points_amount=Decimal("-30"),
                operation_id=new_uuid(), source_module="sales"))
        _account_with_points(conn, master, ("10", None))
        assert _merge(owner, other_owner, master, merged).success
        assert _balance_of(conn, master) == Decimal("80")
        assert _balance_of(conn, merged) == Decimal("0")

    def test_merge_waits_while_the_merged_account_has_reserved_points(self, conn):
        owner, other_owner, master, merged = _people(conn)
        account = _account_with_points(conn, merged, ("100", None))
        with LoyaltyUnitOfWork(conn) as uow:
            uow.transactions.save(LoyaltyTransaction.reserve(
                loyalty_account_id=account, points_amount=Decimal("-20"),
                operation_id=new_uuid(), source_module="sales"))
        _account_with_points(conn, master, ("10", None))
        result = _merge(owner, other_owner, master, merged)
        assert not result.success
        assert "apartad" in result.message
        # Nada se movió: la fusión se revierte completa.
        assert _balance_of(conn, merged) == Decimal("80")
        assert conn.execute("SELECT status FROM customers WHERE id=?",
                            (merged,)).fetchone()[0] != "MERGED"


class TestCredit:
    def test_merged_receivables_move_to_the_survivor_with_a_balanced_entry(self, conn):
        """Decisión del responsable 2026-11-19: las CxC del fusionado pasan al
        superviviente por el caso de uso de Finanzas, con asiento balanceado
        entre las subcuentas de cliente; después el perfil del fusionado se
        cierra."""
        from backend.application.customer_credit.queries.customer_accounts_receivable_summary_query import (
            CustomerAccountsReceivableSummaryQuery,
        )
        from backend.application.use_cases.finance.create_receivable_use_case import (
            CreateReceivableUseCase,
        )
        from backend.application.services.finance.finance_bootstrap import bootstrap_finance

        bootstrap_finance(conn, today=datetime.now().date())  # como al abrir la app
        conn.commit()
        owner, other_owner, master, merged = _people(conn)
        _credit_profile(conn, master)
        _credit_profile(conn, merged)
        CreateReceivableUseCase().execute(
            conn, customer_id=merged, amount="300", document_number="F-9",
            issue_date=datetime.now().date(), operation_id=new_uuid(), source_module="sales")
        assert _merge(owner, other_owner, master, merged).success

        assert [r[0] for r in conn.execute("SELECT customer_id FROM receivables")] == [master]
        assert [r[0] for r in conn.execute("SELECT customer_id FROM financial_documents")] == \
            [master]
        status = conn.execute("SELECT status FROM customer_credit_profiles WHERE customer_id=?",
                              (merged,)).fetchone()[0]
        assert status == "CLOSED"
        assert CustomerAccountsReceivableSummaryQuery(conn).get_summary(
            master).current_exposure == Decimal("300")
        lines = conn.execute(
            "SELECT l.customer_id, l.debit_amount, l.credit_amount FROM journal_lines l"
            " JOIN journal_entries e ON e.id = l.journal_entry_id"
            " WHERE e.posting_purpose='RECEIVABLE_CUSTOMER_TRANSFER'").fetchall()
        assert sorted((r[0], Decimal(r[1]), Decimal(r[2])) for r in lines) == sorted([
            (master, Decimal("300"), Decimal("0")), (merged, Decimal("0"), Decimal("300"))])

    def test_merge_is_refused_when_finance_cannot_post_the_transfer(self, conn):
        """Sin catálogo contable no hay asiento posible: la fusión no ocurre."""
        from backend.application.use_cases.finance.create_receivable_use_case import (
            CreateReceivableUseCase,
        )
        owner, other_owner, master, merged = _people(conn)
        CreateReceivableUseCase().execute(
            conn, customer_id=merged, amount="50", document_number="F-10",
            issue_date=datetime.now().date(), operation_id=new_uuid(), source_module="sales")
        result = _merge(owner, other_owner, master, merged)
        assert not result.success
        assert "cuentas por cobrar" in result.message
        assert [r[0] for r in conn.execute("SELECT customer_id FROM receivables")] == [merged]

    def test_merged_profile_without_balance_is_closed(self, conn):
        owner, other_owner, master, merged = _people(conn)
        _credit_profile(conn, master)
        _credit_profile(conn, merged)
        assert _merge(owner, other_owner, master, merged).success
        status = conn.execute("SELECT status FROM customer_credit_profiles WHERE customer_id=?",
                              (merged,)).fetchone()[0]
        assert status == "CLOSED"

    def test_both_profiles_keep_the_survivor_limit_and_flag_it_for_review(self, conn):
        """Decisión del responsable 2026-11-20 («se revisa»): los límites no se
        suman; el superviviente conserva el suyo y queda marcado para revisión
        (alerta «Revisión periódica pendiente» de la bandeja de crédito)."""
        import json
        from datetime import date

        owner, other_owner, master, merged = _people(conn)
        _credit_profile(conn, master, limit="2000")
        _credit_profile(conn, merged, limit="5000")
        assert _merge(owner, other_owner, master, merged).success

        limit, review_at = conn.execute(
            "SELECT credit_limit, review_at FROM customer_credit_profiles WHERE customer_id=?",
            (master,)).fetchone()
        assert Decimal(limit) == Decimal("2000")
        assert review_at and review_at[:10] <= date.today().isoformat()
        row = conn.execute(
            "SELECT after_json FROM customer_credit_audit_log WHERE customer_id=?"
            " AND action='CUSTOMER_CREDIT_LIMIT_REVIEW_REQUIRED'", (master,)).fetchone()
        assert row is not None
        detail = json.loads(row[0])
        assert (Decimal(detail["survivor_limit"]), Decimal(detail["merged_limit"])) ==             (Decimal("2000"), Decimal("5000"))

    def test_survivor_without_profile_inherits_it(self, conn):
        owner, other_owner, master, merged = _people(conn)
        _credit_profile(conn, merged)
        assert _merge(owner, other_owner, master, merged).success
        assert conn.execute("SELECT customer_id FROM customer_credit_profiles"
                            ).fetchone()[0] == master
        audit = conn.execute("SELECT COUNT(*) FROM customer_credit_audit_log"
                             " WHERE customer_id=?", (master,)).fetchone()[0]
        assert audit >= 1


def test_merge_use_case_writes_no_credit_or_loyalty_table():
    source = (_ROOT / "backend/application/customers/use_cases/merge_use_cases.py").read_text(
        encoding="utf-8")
    assert not re.search(r"(UPDATE|INSERT INTO|DELETE FROM)\s+(customer_credit|loyalty)",
                         source, re.IGNORECASE)
    assert "CustomerCreditUnitOfWork" not in source
    assert "LoyaltyUnitOfWork" not in source


class TestMarkCreditReviewed:
    """Decisión del responsable 2026-11-21: «marcar revisado» quita la marca de
    revisión (la de la fusión y la periódica) y su alerta, con auditoría."""

    _ALERT = "Revisión periódica pendiente"

    def _alerts(self, presenter, customer_id):
        return [row.alerts for row in presenter.read("credit_rows")
                if row.profile.customer_id == customer_id][0]

    def test_marking_reviewed_clears_the_merge_flag_and_its_alert(self, conn):
        import json

        owner, other_owner, master, merged = _people(conn)
        _credit_profile(conn, master, limit="2000")
        _credit_profile(conn, merged, limit="5000")
        assert _merge(owner, other_owner, master, merged).success
        assert self._ALERT in self._alerts(owner, master)

        result = owner.run("mark_credit_reviewed", customer_id=master,
                           reason="límite revisado tras la fusión")
        assert result.success, result.message
        assert self._ALERT not in self._alerts(owner, master)
        row = conn.execute(
            "SELECT actor_user_id, after_json, created_at FROM customer_credit_audit_log"
            " WHERE customer_id=? AND action='CUSTOMER_CREDIT_MARKED_REVIEWED'",
            (master,)).fetchone()
        assert row is not None and row[0] and row[2]
        assert Decimal(json.loads(row[1])["credit_limit"]) == Decimal("2000")

    def test_it_also_clears_the_periodic_review_mark(self, conn):
        owner, _ = presenter_for(conn, "system_owner")
        customer = new_customer(owner, "Abarrotes Norte")
        _credit_profile(conn, customer)
        conn.execute("UPDATE customer_credit_profiles SET review_at='2026-01-01T00:00:00+00:00'"
                     " WHERE customer_id=?", (customer,))
        conn.commit()
        assert self._ALERT in self._alerts(owner, customer)
        assert owner.run("mark_credit_reviewed", customer_id=customer, reason="ok").success
        assert self._ALERT not in self._alerts(owner, customer)

    def test_without_permission_it_is_refused(self, conn):
        owner, _ = presenter_for(conn, "system_owner")
        cashier, _ = presenter_for(conn, "cajero")
        customer = new_customer(owner, "Cremería Este")
        _credit_profile(conn, customer)
        conn.execute("UPDATE customer_credit_profiles SET review_at='2026-01-01T00:00:00+00:00'"
                     " WHERE customer_id=?", (customer,))
        conn.commit()
        result = cashier.run("mark_credit_reviewed", customer_id=customer, reason="ok")
        assert not result.success
        assert result.error_code == "PERMISSION_DENIED", result.message
        assert conn.execute("SELECT review_at FROM customer_credit_profiles WHERE customer_id=?",
                            (customer,)).fetchone()[0] is not None
