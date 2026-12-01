"""TransferCustomerReceivablesUseCase — traspasa las CxC abiertas de un cliente a
otro (SDLC-CRM-001, decisión del responsable 2026-11-19: al fusionar clientes las
CxC del fusionado pasan al superviviente, con asiento balanceado).

El mayor distingue al cliente por la dimensión ``customer_id`` de cada renglón
(no por subcuenta contable), así que el asiento mueve el saldo entre esas
dimensiones dentro de la MISMA cuenta de clientes del perfil SALE:

    Dr Clientes (superviviente) / Cr Clientes (fusionado)

El saldo total de la cuenta no cambia. Una póliza por CxC; idempotente por
``(finance, receivable_id, RECEIVABLE_CUSTOMER_TRANSFER)``. Cada traspaso queda en
la auditoría de Finanzas. Vencimientos, folio e importes no cambian.
"""

from __future__ import annotations

from datetime import date

from backend.application.services.finance.posting_engine import PostingEngine
from backend.application.use_cases.finance._support import require_profile
from backend.domain.finance.enums import AuditAction, JournalType, PostingPurpose
from backend.domain.finance.exceptions import FinanceDomainError
from backend.domain.finance.services.journal_posting_service import LineSpec
from backend.domain.finance.value_objects.posting_reference import PostingReference
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork


class TransferCustomerReceivablesUseCase:
    def __init__(self) -> None:
        self._engine = PostingEngine()

    def execute(self, connection, *, from_customer_id: str, to_customer_id: str,
                transfer_date: date, operation_id: str, actor_user_id: str,
                reason: str) -> list[dict]:
        if not from_customer_id or not to_customer_id or from_customer_id == to_customer_id:
            raise FinanceDomainError("El traspaso de CxC exige dos clientes distintos")
        moved: list[dict] = []
        with FinanceUnitOfWork(connection) as uow:
            for receivable in uow.receivables.list_open_by_customer(from_customer_id):
                amount = receivable.transfer_to_customer(to_customer_id)
                entry_id = None
                if amount.is_positive():
                    profile = require_profile(uow, "SALE", transfer_date,
                                              branch_id=receivable.branch_id)
                    account = profile.account_for("receivable_account_id")
                    entry = self._engine.post(
                        uow, JournalType.ADJUSTMENTS, transfer_date,
                        f"Traspaso de CxC por fusión de clientes: {reason.strip()}",
                        PostingReference("finance", receivable.id,
                                         PostingPurpose.RECEIVABLE_CUSTOMER_TRANSFER,
                                         f"{operation_id}:{receivable.id}"),
                        [LineSpec(account, debit=amount, description="CxC recibida por fusión",
                                  customer_id=to_customer_id,
                                  source_reference=receivable.financial_document_id),
                         LineSpec(account, credit=amount, description="CxC traspasada por fusión",
                                  customer_id=from_customer_id,
                                  source_reference=receivable.financial_document_id)],
                        currency_code=amount.currency_code, branch_id=receivable.branch_id,
                        created_by=actor_user_id)
                    entry_id = entry.id
                uow.receivables.update(receivable)
                uow.financial_documents.reassign_customer(receivable.financial_document_id,
                                                          to_customer_id)
                uow.audit(AuditAction.RECEIVABLE_TRANSFERRED, entity_type="receivable",
                          entity_id=receivable.id, operation_id=operation_id,
                          user_id=actor_user_id, before={"customer_id": from_customer_id},
                          after={"customer_id": to_customer_id,
                                 "outstanding": amount.to_string(),
                                 "journal_entry_id": entry_id},
                          reason=reason, branch_id=receivable.branch_id)
                moved.append({"receivable_id": receivable.id, "amount": amount.to_string(),
                              "journal_entry_id": entry_id})
        return moved
