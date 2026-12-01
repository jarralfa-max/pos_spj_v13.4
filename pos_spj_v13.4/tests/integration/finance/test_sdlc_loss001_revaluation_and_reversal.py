"""SDLC-LOSS-001 (parte contable) — revaluar una merma reversa el asiento anterior
y asienta el nuevo (decisión 2026-11-02: «reversa + asiento»), nunca el total
otra vez; y reversar el inventario de la merma reversa su asiento.

Antes: cada valuación nueva pedía reconocimiento por el monto completo y
Finanzas lo asentaba por ``valuation_id``: dos valuaciones = doble gasto. Y
``LOSS_INVENTORY_REVERSED`` no tenía consumidor.
"""
from __future__ import annotations

from decimal import Decimal

from backend.application.event_handlers.finance.loss_recognition_handler import (
    LOSS_FINANCE_RECOGNITION_REQUESTED,
    LossRecognitionHandler,
)
from backend.application.finance.wiring import wire_finance
from backend.domain.finance.enums import JournalEntryStatus, PostingPurpose
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.shared.events.application_bus import ApplicationEventBus
from backend.shared.ids import new_uuid
from tests.integration.finance.conftest import account_id

OCCURRED = "2026-07-16T18:00:00+00:00"


def _balance(conn, code):
    rows = conn.execute(
        "SELECT jl.base_debit_amount, jl.base_credit_amount FROM journal_lines jl"
        " WHERE jl.account_id = ?", (account_id(conn, code),)).fetchall()
    return sum((Decimal(d) - Decimal(c) for d, c in rows), Decimal("0"))


def _valuation(case_id, amount, **extra):
    event = {"event_id": new_uuid(), "event_name": LOSS_FINANCE_RECOGNITION_REQUESTED,
             "operation_id": new_uuid(), "entity_id": new_uuid(), "loss_case_id": case_id,
             "branch_id": new_uuid(), "user_id": new_uuid(), "timestamp": OCCURRED,
             "currency_code": "MXN", "amount": amount}
    event.update(extra)
    return event


def _entry(conn, valuation_id):
    with FinanceUnitOfWork(conn) as uow:
        return uow.journal_entries.find_by_posting_reference(
            "losses", valuation_id, PostingPurpose.WASTE)


def test_revaluar_reversa_el_asiento_anterior_y_asienta_el_nuevo(bootstrapped_conn):
    case = new_uuid()
    v1 = _valuation(case, "100.00")
    LossRecognitionHandler(bootstrapped_conn).handle(v1)
    v2 = _valuation(case, "120.00", previous_valuation_id=v1["entity_id"],
                    previous_net_loss_value="100.00")
    LossRecognitionHandler(bootstrapped_conn).handle(v2)
    LossRecognitionHandler(bootstrapped_conn).handle(v2)  # reentrega: un efecto

    assert _entry(bootstrapped_conn, v1["entity_id"]).status is JournalEntryStatus.REVERSED
    assert _entry(bootstrapped_conn, v2["entity_id"]).total_debits().to_string() == "120.00"
    assert _balance(bootstrapped_conn, "5110") == Decimal("120.00")
    assert _balance(bootstrapped_conn, "1150") == Decimal("-120.00")
    costo = bootstrapped_conn.execute(
        "SELECT SUM(CAST(direct_cost AS NUMERIC)) FROM profitability_facts"
        " WHERE fact_type='WASTE'").fetchone()[0]
    assert Decimal(str(costo)) == Decimal("120")


def test_revaluacion_espera_al_asiento_anterior_si_aun_no_existe(bootstrapped_conn):
    import pytest

    from backend.domain.finance.exceptions import FinanceDomainError

    case = new_uuid()
    v2 = _valuation(case, "120.00", previous_valuation_id=new_uuid(),
                    previous_net_loss_value="100.00")
    with pytest.raises(FinanceDomainError):
        LossRecognitionHandler(bootstrapped_conn).handle(v2)
    assert bootstrapped_conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


def test_reversar_el_inventario_de_la_merma_reversa_su_asiento(bootstrapped_conn):
    case = new_uuid()
    v1 = _valuation(case, "80.00")
    bus = ApplicationEventBus()
    wire_finance(bus, bootstrapped_conn)
    assert bus.publish(LOSS_FINANCE_RECOGNITION_REQUESTED, v1, strict=True) == 1
    reverso = {"event_id": new_uuid(), "event_name": "LOSS_INVENTORY_REVERSED",
               "operation_id": new_uuid(), "entity_id": case, "branch_id": v1["branch_id"],
               "user_id": new_uuid(), "timestamp": OCCURRED, "reason": "Captura errónea",
               "valuation_id": v1["entity_id"], "net_loss_value": "80.00"}
    assert bus.publish("LOSS_INVENTORY_REVERSED", reverso, strict=True) == 1
    assert _entry(bootstrapped_conn, v1["entity_id"]).status is JournalEntryStatus.REVERSED
    assert _balance(bootstrapped_conn, "5110") == Decimal("0")
