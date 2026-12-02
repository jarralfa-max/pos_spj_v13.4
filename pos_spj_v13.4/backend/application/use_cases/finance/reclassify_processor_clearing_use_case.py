"""Reclasifica a la cuenta de procesadores los cobros que quedaron en la 1120
(SDLC-PAY-004 → requisito de SDLC-PAY-018, decisión 2026-12-01).

Antes de `4fb14341` la venta con tarjeta o procesador cargaba la 1120 («Cuenta
puente») y su devolución la abonaba. Hoy ambos usan el espejo de LA cuenta de
procesadores (1115). Los renglones viejos se identifican por la descripción que
ponían esos manejadores y se trasladan con UN asiento de ajuste balanceado por
sucursal y moneda (Debe 1115 / Haber 1120 por el saldo neto, o al revés), por el
motor de pólizas y con su auditoría. Los renglones originales no se tocan: el
mayor es inmutable. Idempotente: un segundo intento ya no encuentra saldo.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from backend.application.services.finance.posting_engine import PostingEngine
from backend.application.services.finance.treasury_resolution import processor_ledger_account_id
from backend.domain.finance.enums import AuditAction, JournalType, PostingPurpose
from backend.domain.finance.services.journal_posting_service import LineSpec
from backend.domain.finance.value_objects.money import Money
from backend.domain.finance.value_objects.posting_reference import PostingReference
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.shared.ids import new_uuid

#: Prefijos de descripción que ponían los manejadores de venta/devolución.
PROCESSOR_DESCRIPTIONS = ("Tarjeta/procesador venta", "Reembolso a tarjeta",
                          "Reembolso por procesador")
RECLASS_DESCRIPTION = "Reclasificación de cobros con procesador de la 1120 a la 1115 (SDLC-PAY-004)"


def processor_balances_in_clearing(connection) -> dict[tuple[str | None, str], Decimal]:
    """Saldo deudor neto (debe − haber) de esos renglones en la 1120, más lo ya
    reclasificado, por (sucursal, moneda)."""
    condiciones = " OR ".join("l.description LIKE ?" for _ in PROCESSOR_DESCRIPTIONS)
    parametros = [f"{p}%" for p in PROCESSOR_DESCRIPTIONS]
    filas = connection.execute(
        "SELECT l.branch_id, l.currency_code, l.debit_amount, l.credit_amount"
        " FROM journal_lines l JOIN accounts a ON a.id = l.account_id"
        f" WHERE a.code='1120' AND (({condiciones}) OR l.description=?)",
        (*parametros, RECLASS_DESCRIPTION)).fetchall()
    saldos: dict[tuple[str | None, str], Decimal] = {}
    for sucursal, moneda, debe, haber in filas:
        clave = (sucursal, moneda or "MXN")
        saldos[clave] = saldos.get(clave, Decimal("0")) + Decimal(str(debe)) - Decimal(str(haber))
    return {k: v for k, v in saldos.items() if v != 0}


class ReclassifyProcessorClearingUseCase:
    def __init__(self) -> None:
        self._engine = PostingEngine()

    def execute(self, connection, *, entry_date: date, created_by: str = "migration") -> list[str]:
        asientos: list[str] = []
        for (sucursal, moneda), saldo in processor_balances_in_clearing(connection).items():
            operation_id = new_uuid()
            with FinanceUnitOfWork(connection) as uow:
                puente = uow.accounts.get_by_code("1120")
                procesador = processor_ledger_account_id(uow, branch_id=sucursal)
                importe = Money.from_string(str(abs(saldo)), moneda)
                if saldo > 0:     # saldo deudor en la 1120: pasa al debe de la 1115
                    lineas = [LineSpec(procesador, debit=importe, description=RECLASS_DESCRIPTION,
                                       branch_id=sucursal),
                              LineSpec(puente.id, credit=importe, description=RECLASS_DESCRIPTION,
                                       branch_id=sucursal)]
                else:
                    lineas = [LineSpec(puente.id, debit=importe, description=RECLASS_DESCRIPTION,
                                       branch_id=sucursal),
                              LineSpec(procesador, credit=importe, description=RECLASS_DESCRIPTION,
                                       branch_id=sucursal)]
                asiento = self._engine.post(
                    uow, JournalType.ADJUSTMENTS, entry_date, RECLASS_DESCRIPTION,
                    PostingReference("finance", new_uuid(), PostingPurpose.MANUAL, operation_id),
                    lineas, currency_code=moneda, branch_id=sucursal, created_by=created_by)
                uow.audit(AuditAction.JOURNAL_ENTRY_CREATED, entity_type="journal_entry",
                          entity_id=asiento.id, operation_id=operation_id, user_id=created_by,
                          after={"reason": RECLASS_DESCRIPTION, "amount": importe.to_string(),
                                 "branch_id": sucursal}, branch_id=sucursal)
                asientos.append(asiento.id)
        return asientos
