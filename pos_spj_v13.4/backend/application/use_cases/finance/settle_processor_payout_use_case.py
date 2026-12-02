"""SettleProcessorPayoutUseCase — liquidación del procesador de pagos (SDLC-PAY-018).

Decisión del responsable (2026-12-01). Cuando el procesador (Mercado Pago o el
adquirente de tarjetas) deposita lo cobrado, UN asiento balanceado:

    Debe 6140 Comisiones bancarias   comisión (de la tarifa configurada o la conocida)
    Debe 1170 IVA acreditable        IVA de la comisión
    Debe 1110 Bancos                 depósito neto
    Haber 1115 Procesadores de pago  bruto cobrado

El ingreso se reconoció en la venta (contra la 1115, SDLC-PAY-004): aquí no se toca
ninguna cuenta de ingreso. Las cuentas salen del perfil `PROCESSOR_SETTLEMENT`
(comisión = `expense_account_id`, IVA = `tax_account_id`), del espejo de LA cuenta
de procesadores y del espejo de la cuenta bancaria destino; nunca de código.

La comisión puede ser CONOCIDA (la del reporte del procesador, se pasa explícita) o
ESTIMADA (tarifa configurada en Parámetros: `payments.processor_fee_percent`,
`payments.processor_fee_fixed` y `payments.processor_fee_vat_percent`); el
movimiento guarda cuál fue. Idempotente por `operation_id`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from backend.application.services.finance.posting_engine import (
    PostingEngine,
    publish_finance_event,
)
from backend.application.services.finance.treasury_resolution import processor_ledger_account_id
from backend.application.use_cases.finance._support import require_profile, require_treasury
from backend.domain.finance.entities.financial_document import FinancialDocument
from backend.domain.finance.enums import (
    AuditAction,
    FinancialDocumentType,
    JournalType,
    PostingPurpose,
    TreasuryAccountType,
    TreasuryMovementKind,
)
from backend.domain.finance.exceptions import FinanceDomainError, IdempotencyConflictError
from backend.domain.finance.services.journal_posting_service import LineSpec
from backend.domain.finance.value_objects.money import Money
from backend.domain.finance.value_objects.posting_reference import PostingReference
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.shared.events.event_names import EventName
from backend.shared.ids import new_uuid

_CENT = Decimal("0.01")
PROFILE_KEY = "PROCESSOR_SETTLEMENT"
FEE_KNOWN = "KNOWN"
FEE_ESTIMATED = "ESTIMATED"


@dataclass(frozen=True)
class ProcessorFeeTariff:
    """Tarifa configurada del procesador: porcentaje + fijo por liquidación + IVA."""
    percent: Decimal
    fixed: Decimal = Decimal("0")
    vat_percent: Decimal = Decimal("16")

    def fee_for(self, gross: Decimal) -> Decimal:
        return (gross * self.percent / Decimal("100") + self.fixed).quantize(
            _CENT, rounding=ROUND_HALF_UP)


def configured_tariff(connection) -> ProcessorFeeTariff:
    from backend.application.settings.configuration_reader import ConfigurationReader

    lector = ConfigurationReader(connection)
    return ProcessorFeeTariff(
        percent=Decimal(str(lector.get("payments.processor_fee_percent"))),
        fixed=Decimal(str(lector.get("payments.processor_fee_fixed"))),
        vat_percent=Decimal(str(lector.get("payments.processor_fee_vat_percent"))))


def _money(value, currency) -> Money:
    return Money.from_string(str(Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)),
                             currency)


class SettleProcessorPayoutUseCase:
    def __init__(self) -> None:
        self._engine = PostingEngine()

    def execute(self, connection, *, bank_treasury_account_id: str, gross_amount: str,
                settlement_date: date, operation_id: str, created_by: str,
                tariff: ProcessorFeeTariff | None = None, known_fee: str | None = None,
                known_fee_vat: str | None = None, reference: str = "",
                branch_id: str | None = None) -> dict:
        with FinanceUnitOfWork(connection) as uow:
            previo = uow.treasury.find_movement_by_operation_id(operation_id)
            bank = require_treasury(uow, bank_treasury_account_id)
            if bank.account_type is not TreasuryAccountType.BANK and \
                    str(bank.account_type) != TreasuryAccountType.BANK.value:
                raise FinanceDomainError("La liquidación se deposita en una cuenta bancaria")
            moneda = bank.currency_code
            bruto = _money(gross_amount, moneda)
            if not bruto.is_positive():
                raise FinanceDomainError("El bruto liquidado debe ser mayor que cero")
            if known_fee is not None:
                origen = FEE_KNOWN
                comision = _money(known_fee, moneda)
                if known_fee_vat is not None:
                    iva = _money(known_fee_vat, moneda)
                else:
                    tasa = (tariff or configured_tariff(connection)).vat_percent
                    iva = _money(comision.amount * tasa / Decimal("100"), moneda)
            else:
                origen = FEE_ESTIMATED
                tarifa = tariff or configured_tariff(connection)
                if tarifa.percent <= 0 and tarifa.fixed <= 0:
                    raise FinanceDomainError(
                        "Configure la tarifa del procesador (Parámetros → Pagos) o indique la "
                        "comisión conocida del reporte de liquidación")
                comision = _money(tarifa.fee_for(bruto.amount), moneda)
                iva = _money(comision.amount * tarifa.vat_percent / Decimal("100"), moneda)
            neto = bruto.subtract(comision).subtract(iva)
            if not neto.is_positive():
                raise FinanceDomainError("La comisión y su IVA no pueden igualar o superar el bruto")
            if previo is not None:
                if Money.from_string(previo["amount"], previo["currency_code"]).amount != \
                        neto.amount:
                    raise IdempotencyConflictError(
                        f"La operación {operation_id} ya registró otra liquidación")
                return {"journal_entry_id": previo["journal_entry_id"],
                        "net": neto.to_string(), "fee": comision.to_string(),
                        "fee_vat": iva.to_string(), "fee_source": origen}

            sucursal = branch_id or bank.branch_id
            perfil = require_profile(uow, PROFILE_KEY, settlement_date, branch_id=sucursal)
            procesador = processor_ledger_account_id(uow, branch_id=sucursal)
            etiqueta = f"Liquidación procesador {reference}".strip()
            lineas = [
                LineSpec(bank.ledger_account_id, debit=neto,
                         description=f"{etiqueta}: depósito neto", branch_id=sucursal,
                         source_reference=reference),
                LineSpec(perfil.account_for("expense_account_id"), debit=comision,
                         description=f"{etiqueta}: comisión ({origen.lower()})",
                         branch_id=sucursal),
            ]
            if iva.is_positive():
                lineas.append(LineSpec(perfil.account_for("tax_account_id"), debit=iva,
                                       description=f"{etiqueta}: IVA de la comisión",
                                       branch_id=sucursal))
            lineas.append(LineSpec(procesador, credit=bruto,
                                   description=f"{etiqueta}: bruto cobrado", branch_id=sucursal,
                                   source_reference=reference))
            documento = FinancialDocument.create(
                FinancialDocumentType.BANK_DEPOSIT, reference or f"LIQ-{operation_id[-8:]}",
                settlement_date, neto, "finance", new_uuid(), new_uuid(), branch_id=sucursal)
            documento.apply_settlement(neto)
            uow.financial_documents.save(documento)
            asiento = self._engine.post(
                uow, JournalType.BANK, settlement_date, etiqueta,
                PostingReference("finance", documento.id, PostingPurpose.BANK_DEPOSIT,
                                 operation_id),
                lineas, currency_code=moneda, branch_id=sucursal, created_by=created_by,
                source_document_type=FinancialDocumentType.BANK_DEPOSIT.value)
            movimiento = new_uuid()
            uow.treasury.save_movement({
                "id": movimiento, "treasury_account_id": bank.id,
                "kind": TreasuryMovementKind.DEPOSIT.value, "amount": neto.to_string(),
                "currency_code": moneda, "movement_date": settlement_date.isoformat(),
                "counterpart_account_id": procesador, "reference": reference,
                "description": f"{etiqueta} (bruto {bruto.to_string()}, comisión "
                               f"{comision.to_string()} {origen}, IVA {iva.to_string()})",
                "financial_document_id": documento.id, "journal_entry_id": asiento.id,
                "bank_statement_line_id": None, "created_by": created_by,
                "branch_id": sucursal, "operation_id": operation_id,
                "created_at": documento.created_at,
            })
            detalle = {"gross": bruto.to_string(), "net": neto.to_string(),
                       "fee": comision.to_string(), "fee_vat": iva.to_string(),
                       "fee_source": origen, "journal_entry_id": asiento.id,
                       "bank_treasury_account_id": bank.id}
            uow.audit(AuditAction.TREASURY_MOVEMENT, entity_type="treasury_movement",
                      entity_id=movimiento, operation_id=operation_id, user_id=created_by,
                      after=detalle, branch_id=sucursal)
            publish_finance_event(uow, EventName.TREASURY_MOVEMENT_REGISTERED, {
                "treasury_movement_id": movimiento, "kind": "PROCESSOR_SETTLEMENT",
                **detalle}, operation_id=operation_id, entity_id=movimiento,
                branch_id=sucursal, source_document_id=documento.id)
            return detalle
