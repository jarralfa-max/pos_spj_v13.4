"""Conciliación de liquidaciones del procesador (SDLC-PAY-019).

La conciliación bancaria de Finanzas (`StatementLineStatus`) compara el
estado de cuenta del banco contra los asientos. Ésta es OTRA cosa: sigue cada
cobro capturado con el procesador (hoy Mercado Pago) hasta que el procesador
lo liquida y Tesorería registra ese depósito:

    CAPTURED → AWAITING_SETTLEMENT → SETTLED → RECONCILED

y aparta las excepciones para revisión manual, sin adivinar:

- MISSING_PROVIDER_TRANSACTION: el cobro debió liquidarse (fecha de corte que
  da quien importa) y el reporte no lo trae.
- SETTLEMENT_MISMATCH: el bruto del reporte no es el importe cobrado.
- DUPLICATE_REFERENCE: dos cobros, o dos renglones de liquidación, con la
  misma referencia del procesador.
- UNKNOWN_FEE: el reporte no trae la comisión; no se inventa.
- PARTIAL_REFUND: el reporte trae un reembolso menor al cobro.
- MANUAL_REVIEW_REQUIRED: reembolso total, contracargo (su proceso es
  SDLC-PAY-021) o un renglón incoherente.

Dominio puro: sin SQL, sin red, importes `Decimal`.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum

from backend.domain.payments.exceptions import PaymentDomainError, PaymentIntentTransitionError
from backend.shared.ids import new_uuid


class ProcessorSettlementStatus(str, Enum):
    CAPTURED = "CAPTURED"
    AWAITING_SETTLEMENT = "AWAITING_SETTLEMENT"
    SETTLED = "SETTLED"
    RECONCILED = "RECONCILED"
    MISSING_PROVIDER_TRANSACTION = "MISSING_PROVIDER_TRANSACTION"
    SETTLEMENT_MISMATCH = "SETTLEMENT_MISMATCH"
    DUPLICATE_REFERENCE = "DUPLICATE_REFERENCE"
    UNKNOWN_FEE = "UNKNOWN_FEE"
    PARTIAL_REFUND = "PARTIAL_REFUND"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


S = ProcessorSettlementStatus

#: Excepciones: sólo salen por revisión manual (`resolve`).
EXCEPTION_STATUSES = frozenset({
    S.MISSING_PROVIDER_TRANSACTION, S.SETTLEMENT_MISMATCH, S.DUPLICATE_REFERENCE,
    S.UNKNOWN_FEE, S.PARTIAL_REFUND, S.MANUAL_REVIEW_REQUIRED,
})

#: Estados en los que un renglón de liquidación todavía puede aplicarse.
MATCHABLE_STATUSES = frozenset({S.CAPTURED, S.AWAITING_SETTLEMENT,
                                S.MISSING_PROVIDER_TRANSACTION})


class SettlementRecordType(str, Enum):
    SETTLEMENT = "SETTLEMENT"
    REFUND = "REFUND"
    CHARGEBACK = "CHARGEBACK"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class SettlementReportLine:
    """Un renglón del reporte de liquidación, tal como vino (ya leído)."""

    row_number: int
    record_type: SettlementRecordType
    source_id: str | None
    external_reference: str | None
    gross_amount: Decimal
    fee_amount: Decimal | None
    net_amount: Decimal | None
    currency: str
    transaction_date: date | None
    settlement_date: date | None
    pos_id: str | None = None
    store_id: str | None = None
    id: str = field(default_factory=new_uuid)

    @property
    def keys(self) -> frozenset[str]:
        return frozenset(k for k in (self.source_id, self.external_reference) if k)


@dataclass(slots=True)
class ProcessorCapture:
    """Un cobro capturado con el procesador (una línea de pago de la venta)."""

    id: str
    sale_payment_id: str
    sale_id: str
    amount: Decimal
    currency: str
    captured_at: str
    reference: str | None = None
    provider_payment_id: str | None = None
    provider: str = "MERCADO_PAGO"
    method: str = "MERCADO_PAGO"
    branch_id: str | None = None
    cash_session_id: str | None = None
    workstation_id: str | None = None
    cashier_user_id: str | None = None
    status: ProcessorSettlementStatus = S.CAPTURED
    detail: str | None = None
    settlement_line_id: str | None = None
    settled_gross: Decimal | None = None
    settled_fee: Decimal | None = None
    settled_net: Decimal | None = None
    settlement_date: str | None = None
    terminal_id: str | None = None
    payout_operation_id: str | None = None
    resolved_by: str | None = None
    resolution_note: str | None = None
    updated_at: str = field(default_factory=_now)
    version: int = 0

    @property
    def keys(self) -> frozenset[str]:
        return frozenset(k for k in (self.reference, self.provider_payment_id) if k)

    @property
    def operation_date(self) -> str:
        return str(self.captured_at or "")[:10]

    # ── transiciones ───────────────────────────────────────────────────────
    def await_settlement(self) -> None:
        if self.status is S.CAPTURED:
            self._set(S.AWAITING_SETTLEMENT, None)

    def settle(self, line: SettlementReportLine) -> None:
        if self.status not in MATCHABLE_STATUSES:
            raise PaymentIntentTransitionError(
                f"No se liquida un cobro en {self.status.value}")
        self._take(line)
        self._set(S.SETTLED, None)

    def flag(self, status: ProcessorSettlementStatus, detail: str,
             line: SettlementReportLine | None = None) -> None:
        if status not in EXCEPTION_STATUSES:
            raise PaymentDomainError(f"{status.value} no es una excepción")
        if self.status is S.RECONCILED and status is not S.MANUAL_REVIEW_REQUIRED:
            raise PaymentIntentTransitionError("Un cobro conciliado sólo pasa a revisión")
        if line is not None:
            self._take(line)
        self._set(status, detail)

    def reconcile(self, payout_operation_id: str) -> None:
        if self.status is S.RECONCILED and self.payout_operation_id == payout_operation_id:
            return
        if self.status is not S.SETTLED:
            raise PaymentIntentTransitionError(
                f"Sólo un cobro liquidado se concilia (está en {self.status.value})")
        self.payout_operation_id = payout_operation_id
        self._set(S.RECONCILED, None)

    def resolve(self, *, target: ProcessorSettlementStatus, note: str, actor: str) -> None:
        """Revisión manual de una excepción: la persona decide si vuelve a esperar
        liquidación o si lo liquidado se acepta tal cual (con nota)."""
        if self.status not in EXCEPTION_STATUSES:
            raise PaymentIntentTransitionError(
                f"El cobro no está en excepción ({self.status.value})")
        note = str(note or "").strip()
        if not note:
            raise PaymentDomainError("La resolución requiere una nota")
        if not str(actor or "").strip():
            raise PaymentDomainError("La resolución requiere quién la hace")
        if target is S.SETTLED:
            if self.settled_net is None or self.settlement_line_id is None:
                raise PaymentDomainError(
                    "Sin renglón de liquidación no se puede aceptar como liquidado")
        elif target is not S.AWAITING_SETTLEMENT:
            raise PaymentDomainError("Se resuelve a AWAITING_SETTLEMENT o SETTLED")
        self.resolved_by = str(actor)
        self.resolution_note = note[:500]
        self._set(target, f"resuelto:{self.status.value}")

    def _take(self, line: SettlementReportLine) -> None:
        self.settlement_line_id = line.id
        self.settled_gross = line.gross_amount
        self.settled_fee = line.fee_amount
        self.settled_net = line.net_amount
        self.settlement_date = line.settlement_date.isoformat() if line.settlement_date else None
        self.terminal_id = line.pos_id or self.terminal_id
        if line.source_id and not self.provider_payment_id:
            self.provider_payment_id = line.source_id

    def _set(self, status: ProcessorSettlementStatus, detail: str | None) -> None:
        self.status = status
        self.detail = detail
        self.updated_at = _now()


@dataclass(frozen=True, slots=True)
class SettlementMatchResult:
    #: renglón → cobro al que se aplicó (None = sin cobro local)
    line_outcomes: dict[str, tuple[str | None, str]]
    changed_captures: tuple[str, ...]


def match_settlement_report(captures: list[ProcessorCapture],
                            lines: list[SettlementReportLine], *,
                            missing_cutoff: date | None = None) -> SettlementMatchResult:
    """Aplica un reporte de liquidación a los cobros abiertos (muta los cobros).

    ``missing_cutoff``: los cobros con fecha de operación ≤ corte que sigan sin
    renglón pasan a MISSING_PROVIDER_TRANSACTION. Sin corte no se declara
    faltante a nadie (el plazo de liberación lo conoce quien importa).
    """
    outcomes: dict[str, tuple[str | None, str]] = {}
    changed: set[str] = set()
    for capture in captures:
        if capture.status is S.CAPTURED:
            capture.await_settlement()
            changed.add(capture.id)

    by_key: dict[str, list[ProcessorCapture]] = defaultdict(list)
    for capture in captures:
        for key in capture.keys:
            by_key[key].append(capture)

    settlement_keys: dict[str, int] = defaultdict(int)
    for line in lines:
        if line.record_type is SettlementRecordType.SETTLEMENT:
            for key in line.keys:
                settlement_keys[key] += 1

    for line in lines:
        candidates = {c.id: c for key in line.keys for c in by_key.get(key, [])}
        if not candidates:
            outcomes[line.id] = (None, "UNMATCHED_LINE")
            continue
        if len(candidates) > 1:
            for c in candidates.values():
                if c.status is not S.RECONCILED:
                    c.flag(S.DUPLICATE_REFERENCE, "duplicate_local_reference")
                    changed.add(c.id)
            outcomes[line.id] = (None, S.DUPLICATE_REFERENCE.value)
            continue
        capture = next(iter(candidates.values()))
        outcomes[line.id] = (capture.id, _apply_line(capture, line, settlement_keys))
        changed.add(capture.id)

    if missing_cutoff is not None:
        cutoff = missing_cutoff.isoformat()
        for capture in captures:
            if capture.status is S.AWAITING_SETTLEMENT and capture.operation_date \
                    and capture.operation_date <= cutoff:
                capture.flag(S.MISSING_PROVIDER_TRANSACTION, "not_in_settlement_report")
                changed.add(capture.id)
    return SettlementMatchResult(outcomes, tuple(sorted(changed)))


def _apply_line(capture: ProcessorCapture, line: SettlementReportLine,
                settlement_keys: dict[str, int]) -> str:
    if line.record_type is SettlementRecordType.CHARGEBACK:
        capture.flag(S.MANUAL_REVIEW_REQUIRED, "chargeback", line if capture.settled_net
                     is None else None)
        return S.MANUAL_REVIEW_REQUIRED.value
    if line.record_type is SettlementRecordType.REFUND:
        refunded = abs(line.gross_amount)
        if capture.status is S.RECONCILED:
            # El depósito ya se concilió: el reembolso lo revisa una persona.
            capture.flag(S.MANUAL_REVIEW_REQUIRED, f"refund_after_reconciled:{refunded}"[:64])
            return S.MANUAL_REVIEW_REQUIRED.value
        if refunded < capture.amount:
            capture.flag(S.PARTIAL_REFUND, f"refund:{refunded}")
            return S.PARTIAL_REFUND.value
        capture.flag(S.MANUAL_REVIEW_REQUIRED, "full_refund")
        return S.MANUAL_REVIEW_REQUIRED.value
    if capture.status not in MATCHABLE_STATUSES:
        # Ya liquidado, conciliado o en excepción: un segundo renglón no se aplica solo.
        if capture.status in {S.SETTLED, S.RECONCILED} \
                and capture.settlement_line_id != line.id:
            capture.flag(S.DUPLICATE_REFERENCE, "settled_twice")
            return S.DUPLICATE_REFERENCE.value
        return "ALREADY_" + capture.status.value
    if any(settlement_keys[k] > 1 for k in line.keys):
        capture.flag(S.DUPLICATE_REFERENCE, "duplicate_provider_reference", line)
        return S.DUPLICATE_REFERENCE.value
    if line.currency != capture.currency or line.gross_amount != capture.amount:
        capture.flag(S.SETTLEMENT_MISMATCH,
                     f"gross:{line.gross_amount}{line.currency}"[:64], line)
        return S.SETTLEMENT_MISMATCH.value
    if line.fee_amount is None or line.net_amount is None:
        capture.flag(S.UNKNOWN_FEE, "fee_not_in_report", line)
        return S.UNKNOWN_FEE.value
    if line.net_amount <= 0 or line.net_amount > line.gross_amount \
            or line.gross_amount - line.fee_amount < line.net_amount:
        capture.flag(S.MANUAL_REVIEW_REQUIRED, "incoherent_amounts", line)
        return S.MANUAL_REVIEW_REQUIRED.value
    capture.settle(line)
    return S.SETTLED.value
