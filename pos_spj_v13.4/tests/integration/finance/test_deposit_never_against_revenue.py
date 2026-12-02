"""SDLC-PAY-018 (parcial) — un depósito nunca usa una cuenta de ingreso como
contrapartida.

La venta con Mercado Pago ya reconoce el ingreso contra la cuenta del
procesador (PAY-004). Registrar el depósito de esa liquidación contra Ventas
volvía a reconocer el ingreso: `RegisterTreasuryMovementUseCase` aceptaba
cualquier contrapartida. La liquidación con comisión e IVA sigue BLOQUEADA
(¿qué cuentas?).
"""
from __future__ import annotations

from datetime import date

import pytest

from backend.application.use_cases.finance.register_treasury_movement_use_case import (
    RegisterTreasuryMovementUseCase,
)
from backend.domain.finance.enums import TreasuryAccountType, TreasuryMovementKind
from backend.domain.finance.exceptions import FinanceDomainError
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.shared.ids import new_uuid

TODAY = date(2026, 7, 16)


def _bank(conn):
    with FinanceUnitOfWork(conn) as uow:
        return {a.account_type: a for a in uow.treasury.list_active()}[TreasuryAccountType.BANK]


def _account(conn, *types):
    marcas = ",".join("?" for _ in types)
    return conn.execute(f"SELECT id FROM accounts WHERE account_type IN ({marcas})"
                        " AND posting_allowed=1 ORDER BY code LIMIT 1", types).fetchone()[0]


def _deposit(conn, counterpart):
    return RegisterTreasuryMovementUseCase().execute(
        conn, treasury_account_id=_bank(conn).id, kind=TreasuryMovementKind.DEPOSIT,
        amount="285.00", movement_date=TODAY, operation_id=new_uuid(),
        counterpart_account_id=counterpart, reference="LIQ-MP-1",
        description="Depósito de liquidación", created_by="tester")


@pytest.mark.parametrize("tipos", [("REVENUE",), ("OTHER_INCOME",), ("CONTRA_REVENUE",)])
def test_un_deposito_contra_una_cuenta_de_ingreso_se_rechaza(bootstrapped_conn, tipos):
    try:
        cuenta = _account(bootstrapped_conn, *tipos)
    except TypeError:
        pytest.skip(f"El catálogo sembrado no tiene cuentas {tipos}")
    antes = bootstrapped_conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
    with pytest.raises(FinanceDomainError, match="ingreso"):
        _deposit(bootstrapped_conn, cuenta)
    assert bootstrapped_conn.execute("SELECT COUNT(*) FROM journal_entries"
                                     ).fetchone()[0] == antes


def test_un_deposito_contra_un_activo_se_registra(bootstrapped_conn):
    """Liquidación sin comisión: el banco recibe y el procesador baja."""
    with FinanceUnitOfWork(bootstrapped_conn) as uow:
        procesador = {a.account_type: a for a in uow.treasury.list_active()}.get(
            TreasuryAccountType.PAYMENT_PROCESSOR)
    if procesador is None:
        pytest.skip("Sin cuenta de procesador sembrada")
    entry_id = _deposit(bootstrapped_conn, procesador.ledger_account_id)
    assert entry_id
