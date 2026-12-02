"""Baja y alta de promociones por WhatsApp (SDLC-WA-035, decisión 2026-12-01).

* La baja es SÓLO de marketing. Siguen llegando los mensajes transaccionales:
  confirmación de pedido, ajuste de peso que requiere su aprobación, enlace de
  pago que el cliente pidió y pago recibido, pedido listo / repartidor en camino
  / entregado, cotización pedida, respuestas cuando el cliente escribe primero y
  la confirmación de la baja.
* Se bloquean: promociones, campañas, sorteos, recordatorios no solicitados y
  avisos de puntos o recompensas.
* Baja: el mensaje COMPLETO, sin distinguir mayúsculas ni acentos, es
  exactamente una de las frases de baja, o el botón «Dejar de recibir
  promociones». Nunca «CANCELAR» sola (es la palabra para cancelar un flujo).
* Alta de nuevo: «ALTA» o «QUIERO PROMOCIONES».

Puro: sin dependencias del ERP ni de la red.
"""
from __future__ import annotations

import unicodedata
from enum import Enum
from typing import Optional

OPT_OUT_PHRASES = frozenset({
    "BAJA", "STOP", "ALTO", "CANCELAR PROMOCIONES", "NO MAS PROMOCIONES", "DESUSCRIBIR",
})
OPT_IN_PHRASES = frozenset({"ALTA", "QUIERO PROMOCIONES"})

OPT_OUT_BUTTON_ID = "promo_baja"
OPT_OUT_BUTTON_TITLE = "Dejar de recibir promociones"

OPT_OUT = "OPT_OUT"
OPT_IN = "OPT_IN"


def normalize_message(text: str) -> str:
    """Mayúsculas, sin acentos y con los espacios colapsados (no quita otros signos:
    la frase tiene que ser exactamente la del catálogo)."""
    base = unicodedata.normalize("NFKD", text or "")
    sin_acentos = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(sin_acentos.upper().split())


def classify_marketing_command(text: str, button_id: str = "") -> Optional[str]:
    if button_id == OPT_OUT_BUTTON_ID:
        return OPT_OUT
    frase = normalize_message(text)
    if frase in OPT_OUT_PHRASES or frase == normalize_message(OPT_OUT_BUTTON_TITLE):
        return OPT_OUT
    if frase in OPT_IN_PHRASES:
        return OPT_IN
    return None


class MessageCategory(str, Enum):
    TRANSACTIONAL = "TRANSACTIONAL"
    MARKETING = "MARKETING"


#: Tipos de mensaje que siguen llegando después de una baja.
TRANSACTIONAL_KINDS = frozenset({
    "ORDER_CONFIRMATION", "WEIGHT_ADJUSTMENT_APPROVAL", "PAYMENT_LINK_REQUESTED",
    "PAYMENT_RECEIVED", "ORDER_READY", "DRIVER_ON_THE_WAY", "ORDER_DELIVERED",
    "QUOTE_REQUESTED", "CUSTOMER_INITIATED_REPLY", "OPT_OUT_CONFIRMATION",
})
#: Tipos de mensaje que una baja bloquea.
MARKETING_KINDS = frozenset({
    "PROMOTION", "CAMPAIGN", "SWEEPSTAKE", "UNSOLICITED_REMINDER", "LOYALTY_POINTS",
    "LOYALTY_REWARD",
})


def category_for(kind: str) -> MessageCategory:
    """Un tipo desconocido cuenta como marketing: ante la duda, no se manda a quien
    pidió la baja (falla cerrado)."""
    return (MessageCategory.TRANSACTIONAL if str(kind or "").upper() in TRANSACTIONAL_KINDS
            else MessageCategory.MARKETING)


__all__ = [
    "MARKETING_KINDS", "MessageCategory", "OPT_IN", "OPT_IN_PHRASES", "OPT_OUT",
    "OPT_OUT_BUTTON_ID", "OPT_OUT_BUTTON_TITLE", "OPT_OUT_PHRASES", "TRANSACTIONAL_KINDS",
    "category_for", "classify_marketing_command", "normalize_message",
]
