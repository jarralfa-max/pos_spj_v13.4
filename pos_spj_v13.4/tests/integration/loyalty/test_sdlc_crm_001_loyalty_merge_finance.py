"""SDLC-CRM-001 — el traspaso de puntos por fusión conserva el orden FIFO de las
acumulaciones y el puente Fidelidad→Finanzas lo contabiliza sin descuadre."""

from __future__ import annotations

from decimal import Decimal

from backend.application.loyalty.use_cases.customer_merge_use_cases import (
    TransferLoyaltyOnCustomerMergeUseCase,
)
from backend.domain.loyalty.policies.balance_policy import LoyaltyBalancePolicy
from backend.infrastructure.db.repositories.loyalty.unit_of_work import LoyaltyUnitOfWork
from backend.shared.ids import new_uuid
from tests.integration.loyalty.test_loyalty_finance_posting import (  # noqa: F401 - fixtures
    AUTH,
    _accrue,
    _balance,
    _entries_balance,
    _ok,
    _redeem,
    conn,
    template_db,
)


def _account_for(conn, customer_id: str) -> str:
    from backend.domain.loyalty.entities.loyalty_account import LoyaltyAccount

    with LoyaltyUnitOfWork(conn) as uow:
        account = LoyaltyAccount.create(customer_id)
        uow.accounts.save(account)
    return account.id


def _merge(conn, merged: str, master: str):
    return _ok(TransferLoyaltyOnCustomerMergeUseCase().execute(
        conn, merged_customer_id=merged, master_customer_id=master,
        actor_user_id=new_uuid(), operation_id=new_uuid()))


def _points(conn, account_id: str) -> Decimal:
    return LoyaltyBalancePolicy.balance(
        LoyaltyUnitOfWork(conn).transactions.list_for_account(account_id))


def test_transferred_lots_keep_their_fifo_order(conn):
    from backend.application.loyalty.use_cases.ledger_use_cases import (
        ExpireLoyaltyPointsUseCase,
    )

    merged, master = new_uuid(), new_uuid()
    source = _account_for(conn, merged)
    target = _account_for(conn, master)
    _accrue(conn, source, 100, expires_at="2030-01-01T00:00:00+00:00")  # la más vieja
    _accrue(conn, source, 40)                                           # la más nueva
    _merge(conn, merged, master)

    _redeem(conn, target, 100)  # FIFO: consume la acumulación vieja completa
    _ok(ExpireLoyaltyPointsUseCase(AUTH).execute(
        conn, before_iso="2031-01-01T00:00:00+00:00", operation_id_prefix=new_uuid()))

    assert _points(conn, target) == Decimal("40")


def test_finance_bridge_posts_the_transfer_without_imbalance(conn):
    from backend.application.loyalty.integrations.finance_posting import (
        LoyaltyFinancePostingService,
    )
    from tests.integration._governed_settings import set_setting

    merged, master = new_uuid(), new_uuid()
    source = _account_for(conn, merged)
    target = _account_for(conn, master)
    set_setting(conn, "loyalty.point_value", "0.10")
    _accrue(conn, source, 100)
    LoyaltyFinancePostingService(conn).run()
    set_setting(conn, "loyalty.point_value", "0.20")
    _accrue(conn, source, 100)
    LoyaltyFinancePostingService(conn).run()
    assert _balance(conn, "2130") == Decimal("-30.00")

    _merge(conn, merged, master)
    summary = LoyaltyFinancePostingService(conn).run()
    assert summary.failed == 0, summary.warnings
    # El pasivo no cambia: se retira del fusionado lo mismo que se reconoce al superviviente.
    assert _balance(conn, "2130") == Decimal("-30.00")
    _entries_balance(conn)

    _redeem(conn, target, 200)
    assert LoyaltyFinancePostingService(conn).run().failed == 0
    assert _balance(conn, "2130") == Decimal("0")
    _entries_balance(conn)
