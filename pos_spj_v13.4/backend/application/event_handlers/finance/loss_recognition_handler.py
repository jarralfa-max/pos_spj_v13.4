"""LOSS_FINANCE_RECOGNITION_REQUESTED — la merma valuada llega al mayor (§20).

Mermas valúa el expediente (costo bruto menos lo recuperado) y pide a Finanzas
reconocer la pérdida neta. Es costo, nunca dinero:

    Dr Merma (gasto)  /  Cr Inventario        por la pérdida neta

con la sucursal del expediente como dimensión. Además deja el hecho analítico
WASTE para la rentabilidad por sucursal (§33). Idempotente por evento y por
valuación (una valuación no se reconoce dos veces).
"""

from __future__ import annotations

from decimal import Decimal

from backend.application.event_handlers.finance.handler_base import FinanceEventHandler
from backend.application.services.finance.posting_engine import PostingEngine
from backend.domain.finance.enums import JournalEntryStatus, JournalType, PostingPurpose
from backend.domain.finance.exceptions import FinanceDomainError
from backend.domain.finance.services.journal_posting_service import LineSpec
from backend.domain.finance.value_objects.posting_reference import PostingReference
from backend.shared.ids import derived_uuidv7

LOSS_FINANCE_RECOGNITION_REQUESTED = "LOSS_FINANCE_RECOGNITION_REQUESTED"
LOSS_INVENTORY_REVERSED = "LOSS_INVENTORY_REVERSED"


def _reverse_valuation(engine, uow, *, valuation_id: str, expected_net: str, loss_case_id: str,
                       reversal_date, reason: str, operation_id: str, created_by) -> None:
    """SDLC-LOSS-001: revierte el asiento de una valuación de merma (y su hecho de
    rentabilidad). Si la valuación tenía pérdida y su asiento aún no existe, falla:
    el evento queda pendiente hasta que el anterior se asiente, así nunca quedan
    los dos vivos."""
    original = uow.journal_entries.find_by_posting_reference(
        "losses", valuation_id, PostingPurpose.WASTE)
    if original is None:
        try:
            positive = Decimal(str(expected_net or "0")) > 0
        except ArithmeticError:
            positive = True
        if positive:
            raise FinanceDomainError(
                f"La valuación {valuation_id} aún no tiene asiento que revertir")
        return
    if original.status is JournalEntryStatus.REVERSED:
        return
    engine.reverse(uow, original, reversal_date, reason, operation_id, created_by=created_by)
    for fact in uow.profitability.facts_of(fact_type="WASTE", source_module="losses",
                                           source_document_id=valuation_id):
        mirror = {k: fact[k] for k in fact if k not in ("id", "created_at", "fact_date",
                                                         "operation_id", "line_reference",
                                                         "direct_cost", "journal_entry_id")}
        uow.profitability.record(
            **mirror, line_reference=f"{fact['line_reference']}:reverso",
            direct_cost=str(-Decimal(str(fact["direct_cost"]))),
            journal_entry_id=original.reversed_by_entry_id,
            fact_date=reversal_date.isoformat(), operation_id=operation_id)


class LossRecognitionHandler(FinanceEventHandler):
    event_name = LOSS_FINANCE_RECOGNITION_REQUESTED

    def __init__(self, connection) -> None:
        super().__init__(connection)
        self._engine = PostingEngine()

    def _handle(self, uow, payload: dict) -> None:
        valuation_id = str(payload.get("entity_id") or "").strip()
        loss_case_id = str(payload.get("loss_case_id") or "").strip()
        if not valuation_id or not loss_case_id:
            raise FinanceDomainError(f"{self.event_name}: faltan entity_id o loss_case_id")
        currency = self.currency(payload)
        amount = self.money(payload, "amount", currency)
        # El sobre de Mermas fecha el hecho en ``timestamp``.
        entry_date = self.event_date({**payload, "occurred_at": payload.get("occurred_at")
                                      or payload.get("timestamp")})
        # SDLC-LOSS-001 (decisión 2026-11-02): revaluar = reversa del asiento de
        # la valuación anterior + asiento nuevo por el total nuevo.
        previous = str(payload.get("previous_valuation_id") or "").strip()
        if previous:
            _reverse_valuation(
                self._engine, uow, valuation_id=previous,
                expected_net=payload.get("previous_net_loss_value"),
                loss_case_id=loss_case_id, reversal_date=entry_date,
                reason=f"Revaluación de merma {loss_case_id[-8:]}",
                operation_id=derived_uuidv7(str(payload["operation_id"]), "revaluation-reversal"),
                created_by=payload.get("user_id"))
        if not amount.is_positive():
            return  # todo se recuperó: no hay pérdida que reconocer
        branch_id = payload.get("branch_id")
        profile = self.resolve_profile(uow, "INVENTORY", entry_date)
        entry = self._engine.post(
            uow, JournalType.INVENTORY, entry_date, f"Merma expediente {loss_case_id[-8:]}",
            PostingReference("losses", valuation_id, PostingPurpose.WASTE,
                             str(payload["operation_id"])),
            [
                LineSpec(profile.account_for("waste_expense_account_id"), debit=amount,
                         description="Pérdida neta por merma", branch_id=branch_id),
                LineSpec(profile.account_for("inventory_account_id"), credit=amount,
                         description="Salida de inventario por merma", branch_id=branch_id),
            ],
            currency_code=currency, branch_id=branch_id,
            created_by=payload.get("user_id"))
        uow.profitability.record(
            fact_type="WASTE", source_module="losses", source_document_id=valuation_id,
            line_reference=loss_case_id, journal_entry_id=entry.id,
            fact_date=entry_date.isoformat(), branch_id=branch_id, product_id=None,
            category_id=None, customer_id=None, channel=None, order_id=None, route_id=None,
            quantity="0", net_revenue="0.00", discount="0.00", cost_of_sales="0.00",
            direct_cost=amount.to_string(), currency_code=currency,
            operation_id=str(payload["operation_id"]))


class LossInventoryReversedHandler(FinanceEventHandler):
    """LOSS_INVENTORY_REVERSED (SDLC-LOSS-001): reversar el inventario de una merma
    reversa el asiento de su última valuación."""

    event_name = LOSS_INVENTORY_REVERSED

    def __init__(self, connection) -> None:
        super().__init__(connection)
        self._engine = PostingEngine()

    def _handle(self, uow, payload: dict) -> None:
        loss_case_id = str(payload.get("entity_id") or "").strip()
        valuation_id = str(payload.get("valuation_id") or "").strip()
        if not valuation_id:
            return  # nunca se valuó: no hay asiento que revertir
        entry_date = self.event_date({**payload, "occurred_at": payload.get("occurred_at")
                                      or payload.get("timestamp")})
        _reverse_valuation(
            self._engine, uow, valuation_id=valuation_id,
            expected_net=payload.get("net_loss_value"), loss_case_id=loss_case_id,
            reversal_date=entry_date,
            reason=str(payload.get("reason") or "Reverso de merma"),
            operation_id=str(payload["operation_id"]), created_by=payload.get("user_id"))
