"""Conciliación de liquidaciones del procesador (SDLC-PAY-019).

Ciclo de cada cobro con el procesador:

    CAPTURED → AWAITING_SETTLEMENT → SETTLED → RECONCILED

1. ``ImportProcessorSettlementReportUseCase``: recibe el reporte de
   liquidación YA LEÍDO (CSV de Mercado Pago, `mercado_pago_settlement_report_
   reader`), da de alta los cobros nuevos, aplica los renglones y aparta las
   excepciones. El mismo archivo (misma huella) no se importa dos veces; la
   misma ``operation_id`` devuelve la importación anterior.
2. ``ReconcileProcessorPayoutUseCase``: une cobros LIQUIDADOS con el depósito
   que Tesorería registró (`SettleProcessorPayoutUseCase`, SDLC-PAY-018, con
   su asiento balanceado). Sólo concilia si la suma de los netos es
   EXACTAMENTE el depósito: no se fuerza una diferencia.
3. ``ResolveSettlementExceptionUseCase``: revisión manual de una excepción,
   con nota y autor.
4. ``ProcessorSettlementReportQuery``: totales por sucursal, caja, estación,
   cajero, terminal, proveedor, método, estado y fechas de operación y de
   liquidación.

Nada aquí mueve dinero ni asienta: importar un reporte es información; el
dinero lo asienta la liquidación de Tesorería (PAY-018). Los contracargos son
SDLC-PAY-021: aquí sólo se apartan a revisión.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from decimal import Decimal

from backend.domain.payments.exceptions import PaymentDomainError
from backend.domain.payments.settlement import (
    ProcessorSettlementStatus,
    match_settlement_report,
)
from backend.infrastructure.db.repositories.finance.treasury_repository import TreasuryRepository
from backend.infrastructure.db.repositories.payments.unit_of_work import PaymentsUnitOfWork
from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.payments.settlement")

PROVIDER_MERCADO_PAGO = "MERCADO_PAGO"


class SettlementReportAlreadyImportedError(PaymentDomainError):
    """Ese archivo de liquidación ya se importó (misma huella SHA-256)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ImportProcessorSettlementReportUseCase:
    def execute(self, connection, *, report, operation_id: str, imported_by: str,
                missing_cutoff: date | None = None,
                provider: str = PROVIDER_MERCADO_PAGO) -> dict:
        if not str(operation_id or "").strip():
            raise PaymentDomainError("Falta la clave de la operación")
        if not str(imported_by or "").strip():
            raise PaymentDomainError("Falta quién importa")
        with PaymentsUnitOfWork(connection) as uow:
            previous = uow.settlements.find_import_by_operation(operation_id)
            if previous is not None:
                if previous["file_sha256"] != report.sha256:
                    raise PaymentDomainError(
                        f"La operación {operation_id} ya importó otro archivo")
                return {"import_id": previous["id"], "replayed": True}
            if uow.settlements.find_import(provider=provider,
                                           file_sha256=report.sha256) is not None:
                raise SettlementReportAlreadyImportedError(
                    "Ese reporte de liquidación ya se importó (mismo contenido)")
            nuevos = uow.settlements.register_new_captures(provider=provider)
            captures = uow.settlements.list_for_matching()
            before = {c.id: (c.status, c.version) for c in captures}
            result = match_settlement_report(captures, list(report.lines),
                                             missing_cutoff=missing_cutoff)
            import_id = new_uuid()
            uow.settlements.add_import({
                "id": import_id, "operation_id": operation_id, "provider": provider,
                "file_sha256": report.sha256, "file_name": report.file_name or "",
                "rows_read": len(report.lines), "rows_skipped": len(report.skipped_rows),
                "missing_cutoff": missing_cutoff.isoformat() if missing_cutoff else None,
                "imported_by": imported_by, "imported_at": _now()})
            for line in report.lines:
                capture_id, outcome = result.line_outcomes[line.id]
                uow.settlements.add_line(import_id, line, capture_id, outcome)
            by_id = {c.id: c for c in captures}
            for capture_id in result.changed_captures:
                uow.settlements.save(by_id[capture_id])
            counts: dict[str, int] = {}
            for c in captures:
                counts[c.status.value] = counts.get(c.status.value, 0) + 1
            logger.info("Liquidación %s importada: %d renglones, %d cobros nuevos, %s",
                        import_id, len(report.lines), nuevos, counts)
            return {
                "import_id": import_id, "replayed": False, "new_captures": nuevos,
                "lines": len(report.lines), "skipped_rows": list(report.skipped_rows),
                "unmatched_lines": sum(1 for cid, _ in result.line_outcomes.values()
                                       if cid is None),
                "changed": [cid for cid in result.changed_captures
                            if before.get(cid, (None, None))[0] is not by_id[cid].status],
                "status_counts": counts,
            }


class ReconcileProcessorPayoutUseCase:
    """Une cobros LIQUIDADOS con el depósito registrado por Tesorería."""

    def execute(self, connection, *, capture_ids: list[str], payout_operation_id: str,
                actor: str) -> dict:
        if not capture_ids:
            raise PaymentDomainError("Indica qué cobros cubre el depósito")
        if not str(actor or "").strip():
            raise PaymentDomainError("Falta quién concilia")
        with PaymentsUnitOfWork(connection) as uow:
            movement = TreasuryRepository(connection).find_movement_by_operation_id(
                payout_operation_id)
            if movement is None:
                raise PaymentDomainError(
                    "Tesorería no tiene registrado ese depósito del procesador")
            captures = uow.settlements.list_by_ids(list(dict.fromkeys(capture_ids)))
            if len(captures) != len(set(capture_ids)):
                raise PaymentDomainError("Algún cobro indicado no existe")
            if all(c.status is ProcessorSettlementStatus.RECONCILED
                   and c.payout_operation_id == payout_operation_id for c in captures):
                return {"reconciled": [c.id for c in captures], "replayed": True}
            # Un depósito se concilia UNA vez: otro juego de cobros con el
            # mismo neto no puede colgarse de él (se contaría dos veces).
            if uow.settlements.ids_reconciled_to_payout(payout_operation_id):
                raise PaymentDomainError(
                    "Ese depósito ya está conciliado con otros cobros")
            pending = [c for c in captures if c.status is not ProcessorSettlementStatus.SETTLED]
            if pending:
                raise PaymentDomainError(
                    "Sólo se concilian cobros liquidados: "
                    + ", ".join(f"{c.id} ({c.status.value})" for c in pending))
            if any(c.currency != str(movement["currency_code"]) for c in captures):
                raise PaymentDomainError("La moneda de los cobros no es la del depósito")
            total = sum((c.settled_net for c in captures), Decimal("0"))
            deposit = Decimal(str(movement["amount"]))
            if total != deposit:
                raise PaymentDomainError(
                    f"Los netos liquidados suman {total} y el depósito es {deposit}: "
                    "revisa la liquidación antes de conciliar")
            for c in captures:
                c.reconcile(payout_operation_id)
                uow.settlements.save(c)
            logger.info("Depósito %s conciliado con %d cobros por %s",
                        payout_operation_id, len(captures), actor)
            return {"reconciled": [c.id for c in captures], "replayed": False,
                    "net": str(total)}


class ResolveSettlementExceptionUseCase:
    def execute(self, connection, *, capture_id: str, target: str, note: str,
                actor: str) -> dict:
        with PaymentsUnitOfWork(connection) as uow:
            capture = uow.settlements.get(capture_id)
            if capture is None:
                raise PaymentDomainError("Cobro en conciliación inexistente")
            previous = capture.status
            capture.resolve(target=ProcessorSettlementStatus(target), note=note, actor=actor)
            uow.settlements.save(capture)
            logger.info("Excepción %s del cobro %s resuelta a %s por %s",
                        previous.value, capture.id, capture.status.value, actor)
            return {"capture_id": capture.id, "from": previous.value,
                    "to": capture.status.value}


class ProcessorSettlementReportQuery:
    """Totales por dimensión. ``branch_ids`` = sucursales que el usuario puede
    ver (None = todas, para el corporativo con alcance global)."""

    def summarize(self, connection, *, group_by: tuple[str, ...],
                  branch_ids: tuple[str, ...] | None = None,
                  date_from: str | None = None, date_to: str | None = None) -> list[dict]:
        with PaymentsUnitOfWork(connection) as uow:
            return uow.settlements.summarize(group_by=tuple(group_by), branch_ids=branch_ids,
                                             date_from=date_from, date_to=date_to)
