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

Fase C (respuesta del 2026-12-01): la tarifa sólo ESTIMA. Cada liquidación captura
la comisión REAL del reporte de Mercado Pago (obligatoria). La tarifa es por medio
de cobro (Point, enlace de pago, QR) y plazo de liberación (Parámetros →
`payments.processor_fee_tariffs`; las claves anteriores
`payments.processor_fee_percent/_fixed/_vat_percent` quedan como tarifa general
de compatibilidad). Con estimación, DOS asientos balanceados:

1. Liquidación: Debe 1110 depósito real, Debe 6140 comisión estimada, Debe 1170
   IVA estimado; Haber 1115 lo explicado por la estimación.
2. Diferencia (comisión real − estimada): 6140 y 1170 por la diferencia contra
   la 1115 (cargo si la real fue mayor, abono si fue menor).

Así el banco queda con UN renglón igual al depósito (concilia 1:1), la 1115 se
salda por el bruto y la comisión termina en la real. Sin tarifa configurada para
ese medio y plazo, un solo asiento con la comisión real (como antes). Las cuentas
de la diferencia son las mismas del perfil `PROCESSOR_SETTLEMENT` y el espejo de
la cuenta de procesadores: no hay cuenta nueva. Idempotente por `operation_id`.
"""

from __future__ import annotations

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
from backend.domain.finance.services.processor_fee_tariff import (
    ProcessorFeeTariff,
    parse_tariff_table,
    tariff_for,
)
from backend.shared.ids import derived_uuidv7, new_uuid

_CENT = Decimal("0.01")
PROFILE_KEY = "PROCESSOR_SETTLEMENT"
FEE_KNOWN = "KNOWN"
FEE_ESTIMATED = "ESTIMATED"
TARIFFS_KEY = "payments.processor_fee_tariffs"


def _scope(branch_id: str | None):
    from backend.domain.settings.enums import ScopeType

    return {ScopeType.BRANCH: branch_id} if branch_id else None


def configured_tariff(connection, *, branch_id: str | None = None) -> ProcessorFeeTariff:
    """Tarifa general de compatibilidad (claves de la fase B)."""
    from backend.application.settings.configuration_reader import ConfigurationReader

    lector = ConfigurationReader(connection)
    contexto = _scope(branch_id)
    return ProcessorFeeTariff(
        percent=Decimal(str(lector.get("payments.processor_fee_percent", context=contexto))),
        fixed=Decimal(str(lector.get("payments.processor_fee_fixed", context=contexto))),
        vat_percent=Decimal(str(lector.get("payments.processor_fee_vat_percent",
                                           context=contexto))))


def estimating_tariff(connection, *, collection_method: str | None,
                      release_days: int | None,
                      branch_id: str | None = None) -> ProcessorFeeTariff | None:
    """La tarifa de ESE medio y plazo; si no hay, la general de compatibilidad si
    tiene valores; si tampoco, None (sin estimación: sólo la comisión real)."""
    from backend.application.settings.configuration_reader import ConfigurationReader

    tabla = parse_tariff_table(ConfigurationReader(connection).get(
        TARIFFS_KEY, context=_scope(branch_id)))
    tarifa = tariff_for(tabla, collection_method, release_days)
    if tarifa is not None:
        return tarifa
    general = configured_tariff(connection, branch_id=branch_id)
    return general if general.configured else None


def _money(value, currency) -> Money:
    return Money.from_string(str(Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)),
                             currency)


class SettleProcessorPayoutUseCase:
    def __init__(self) -> None:
        self._engine = PostingEngine()

    def execute(self, connection, *, bank_treasury_account_id: str, gross_amount: str,
                settlement_date: date, operation_id: str, created_by: str,
                known_fee: str | None = None, known_fee_vat: str | None = None,
                collection_method: str | None = None, release_days: int | None = None,
                tariff: ProcessorFeeTariff | None = None, reference: str = "",
                branch_id: str | None = None) -> dict:
        """``known_fee`` = comisión REAL del reporte de liquidación (obligatoria).
        ``tariff`` sustituye la configurada (pruebas / captura explícita)."""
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
            if known_fee is None or str(known_fee).strip() == "":
                raise FinanceDomainError(
                    "Capture la comisión real del reporte de liquidación del procesador: "
                    "la tarifa sólo estima")
            estimada = tariff if tariff is not None and tariff.configured else (
                None if tariff is not None else estimating_tariff(
                    connection, collection_method=collection_method,
                    release_days=release_days, branch_id=branch_id or bank.branch_id))
            comision = _money(known_fee, moneda)
            if comision.amount < 0:
                raise FinanceDomainError("La comisión real no puede ser negativa")
            if known_fee_vat is not None and str(known_fee_vat).strip() != "":
                iva = _money(known_fee_vat, moneda)
            else:
                tasa = (estimada or configured_tariff(
                    connection, branch_id=branch_id or bank.branch_id)).vat_percent
                iva = _money(comision.amount * tasa / Decimal("100"), moneda)
            if iva.amount < 0:
                raise FinanceDomainError("El IVA de la comisión no puede ser negativo")
            neto = bruto.subtract(comision).subtract(iva)
            if not neto.is_positive():
                raise FinanceDomainError("La comisión y su IVA no pueden igualar o superar el bruto")
            if estimada is not None:
                comision_est = _money(estimada.fee_for(bruto.amount), moneda)
                iva_est = _money(estimada.vat_for(comision_est.amount), moneda)
            else:
                comision_est, iva_est = comision, iva
            dif_comision = comision.subtract(comision_est)
            dif_iva = iva.subtract(iva_est)
            detalle_tarifa = {
                "fee_source": FEE_KNOWN,
                "estimated_fee": comision_est.to_string() if estimada else None,
                "estimated_fee_vat": iva_est.to_string() if estimada else None,
                "fee_difference": dif_comision.to_string() if estimada else None,
                "fee_vat_difference": dif_iva.to_string() if estimada else None,
                "collection_method": (str(collection_method).upper()
                                      if collection_method else None),
                "release_days": release_days,
            }
            if previo is not None:
                if Money.from_string(previo["amount"], previo["currency_code"]).amount != \
                        neto.amount:
                    raise IdempotencyConflictError(
                        f"La operación {operation_id} ya registró otra liquidación")
                return {"journal_entry_id": previo["journal_entry_id"],
                        "net": neto.to_string(), "fee": comision.to_string(),
                        "fee_vat": iva.to_string(), **detalle_tarifa}

            sucursal = branch_id or bank.branch_id
            perfil = require_profile(uow, PROFILE_KEY, settlement_date, branch_id=sucursal)
            procesador = processor_ledger_account_id(uow, branch_id=sucursal)
            cuenta_comision = perfil.account_for("expense_account_id")
            cuenta_iva = perfil.account_for("tax_account_id")
            etiqueta = f"Liquidación procesador {reference}".strip()
            explicado = neto.add(comision_est).add(iva_est)
            origen_linea = "estimada" if estimada else "real"
            lineas = [
                LineSpec(bank.ledger_account_id, debit=neto,
                         description=f"{etiqueta}: depósito neto", branch_id=sucursal,
                         source_reference=reference),
            ]
            if comision_est.is_positive():
                lineas.append(LineSpec(cuenta_comision, debit=comision_est,
                                       description=f"{etiqueta}: comisión ({origen_linea})",
                                       branch_id=sucursal))
            if iva_est.is_positive():
                lineas.append(LineSpec(cuenta_iva, debit=iva_est,
                                       description=f"{etiqueta}: IVA de la comisión "
                                                   f"({origen_linea})",
                                       branch_id=sucursal))
            lineas.append(LineSpec(procesador, credit=explicado,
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
            asiento_dif = self._post_difference(
                uow, documento_id=documento.id, operation_id=operation_id,
                settlement_date=settlement_date, etiqueta=etiqueta, moneda=moneda,
                sucursal=sucursal, created_by=created_by, procesador=procesador,
                cuenta_comision=cuenta_comision, cuenta_iva=cuenta_iva,
                dif_comision=dif_comision, dif_iva=dif_iva, reference=reference)
            movimiento = new_uuid()
            uow.treasury.save_movement({
                "id": movimiento, "treasury_account_id": bank.id,
                "kind": TreasuryMovementKind.DEPOSIT.value, "amount": neto.to_string(),
                "currency_code": moneda, "movement_date": settlement_date.isoformat(),
                "counterpart_account_id": procesador, "reference": reference,
                "description": f"{etiqueta} (bruto {bruto.to_string()}, comisión real "
                               f"{comision.to_string()}, IVA {iva.to_string()}"
                               + (f"; estimada {comision_est.to_string()} + IVA "
                                  f"{iva_est.to_string()}" if estimada else "") + ")",
                "financial_document_id": documento.id, "journal_entry_id": asiento.id,
                "bank_statement_line_id": None, "created_by": created_by,
                "branch_id": sucursal, "operation_id": operation_id,
                "created_at": documento.created_at,
            })
            detalle = {"gross": bruto.to_string(), "net": neto.to_string(),
                       "fee": comision.to_string(), "fee_vat": iva.to_string(),
                       **detalle_tarifa, "journal_entry_id": asiento.id,
                       "fee_difference_journal_entry_id": (asiento_dif.id if asiento_dif
                                                           else None),
                       "bank_treasury_account_id": bank.id}
            uow.audit(AuditAction.TREASURY_MOVEMENT, entity_type="treasury_movement",
                      entity_id=movimiento, operation_id=operation_id, user_id=created_by,
                      after=detalle, branch_id=sucursal)
            publish_finance_event(uow, EventName.TREASURY_MOVEMENT_REGISTERED, {
                "treasury_movement_id": movimiento, "kind": "PROCESSOR_SETTLEMENT",
                **detalle}, operation_id=operation_id, entity_id=movimiento,
                branch_id=sucursal, source_document_id=documento.id)
            return detalle

    def _post_difference(self, uow, *, documento_id, operation_id, settlement_date, etiqueta,
                         moneda, sucursal, created_by, procesador, cuenta_comision,
                         cuenta_iva, dif_comision: Money, dif_iva: Money, reference):
        """Asiento propio de la diferencia comisión real − estimada. Positiva: cargo a
        comisión/IVA; negativa: abono. La 1115 recibe la contrapartida."""
        lineas: list[LineSpec] = []
        for cuenta, dif, nombre in ((cuenta_comision, dif_comision, "comisión"),
                                    (cuenta_iva, dif_iva, "IVA de la comisión")):
            if dif.is_zero():
                continue
            texto = f"{etiqueta}: diferencia de {nombre} (real − estimada)"
            if dif.is_positive():
                lineas.append(LineSpec(cuenta, debit=dif, description=texto,
                                       branch_id=sucursal))
            else:
                lineas.append(LineSpec(cuenta, credit=dif.negate(), description=texto,
                                       branch_id=sucursal))
        total = dif_comision.add(dif_iva)
        if total.is_positive():
            lineas.append(LineSpec(procesador, credit=total, branch_id=sucursal,
                                   description=f"{etiqueta}: diferencia de comisión",
                                   source_reference=reference))
        elif not total.is_zero():
            lineas.append(LineSpec(procesador, debit=total.negate(), branch_id=sucursal,
                                   description=f"{etiqueta}: diferencia de comisión",
                                   source_reference=reference))
        if not lineas:
            return None
        return self._engine.post(
            uow, JournalType.BANK, settlement_date,
            f"{etiqueta}: diferencia de comisión",
            PostingReference("finance", documento_id, PostingPurpose.RECONCILIATION_ADJUSTMENT,
                             derived_uuidv7(operation_id, "processor-fee-difference")),
            lineas, currency_code=moneda, branch_id=sucursal, created_by=created_by,
            source_document_type=FinancialDocumentType.BANK_DEPOSIT.value)
