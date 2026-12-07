"""Capa anticorrupción de estados de Mercado Pago (SDLC-PAY-007).

Tabla EXPLÍCITA estado externo → estado interno (`PaymentIntentStatus`). Un
estado que no está en la tabla es DESCONOCIDO: se resuelve consultando de
nuevo, nunca se supone aprobado ni rechazado.

Cubre los estados de la orden (Orders API: Point/QR) y del pago (Payments
API: Checkout). Estados de la orden de Point revalidados por SDLC-PAY-009 contra la
documentación vigente (2026-12-07). ``action_required`` sigue PENDIENTE: la
terminal pide confirmación; lo resuelve la consulta o una persona.
"""
from __future__ import annotations

from backend.domain.payments.enums import PaymentIntentStatus as S

EXTERNAL_TO_INTERNAL: dict[str, S] = {
    # Orden (Orders API)
    "created": S.PENDING,
    "at_terminal": S.PENDING,
    "processing": S.PENDING,
    "action_required": S.PENDING,
    "processed": S.APPROVED,
    "failed": S.REJECTED,
    "canceled": S.CANCELLED,
    "expired": S.EXPIRED,
    "refunded": S.REFUNDED,
    # Pago (Payments API)
    "pending": S.PENDING,
    "in_process": S.PENDING,
    "authorized": S.PENDING,
    "approved": S.APPROVED,
    "rejected": S.REJECTED,
    "cancelled": S.CANCELLED,
    "charged_back": S.REVIEW_REQUIRED,
    "in_mediation": S.REVIEW_REQUIRED,
}

#: Detalles con los que una orden "processed" sí es un cobro acreditado.
#: SDLC-PAY-009 (documentación de Point consultada el 2026-12-07): la orden
#: procesada y acreditada llega como processed/processed; processed/accredited
#: es la captura en modo manual; processed/partially_refunded va a revisión.
_ACCREDITED_DETAILS = frozenset({"", "accredited", "processed"})


def translate_status(external_status: str | None, status_detail: str | None = None) -> S:
    key = str(external_status or "").strip().lower()
    internal = EXTERNAL_TO_INTERNAL.get(key, S.UNKNOWN)
    if key == "processed" and str(status_detail or "").strip().lower() not in _ACCREDITED_DETAILS:
        # Procesada pero no acreditada completa (p. ej. reembolso parcial):
        # la decide una persona.
        return S.REVIEW_REQUIRED
    return internal
