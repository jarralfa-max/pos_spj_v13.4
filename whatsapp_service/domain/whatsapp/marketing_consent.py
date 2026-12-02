"""Baja y alta de promociones por WhatsApp (SDLC-WA-035, decisión 2026-12-01).

* La baja es SÓLO de marketing. Siguen llegando los mensajes transaccionales:
  confirmación de pedido, ajuste de peso que requiere su aprobación, enlace de
  pago que el cliente pidió y pago recibido, pedido listo / repartidor en camino
  / entregado, cotización pedida, respuestas cuando el cliente escribe primero y
  la confirmación de la baja.
* Se bloquean: promociones, campañas, sorteos, recordatorios no solicitados y
  avisos de puntos o recompensas.
* Baja: el mensaje COMPLETO, sin distinguir mayúsculas ni acentos, es
  exactamente una de las frases de baja, el texto tecleado «Dejar de recibir
  promociones» o el botón «No más promociones» (id ``promo_baja``; etiqueta
  corta decidida el 2026-12-01 porque un botón de respuesta admite 20
  caracteres). Nunca «CANCELAR» sola (es la palabra para cancelar un flujo).
* Todo mensaje de MARKETING lleva el botón de baja (``with_opt_out_button`` /
  ``with_opt_out_row``); si no cabe, el mensaje no se manda.
* Alta de nuevo: «ALTA» o «QUIERO PROMOCIONES».

Puro: sin dependencias del ERP ni de la red.
"""
from __future__ import annotations

import unicodedata
from enum import Enum
from typing import Dict, List, Optional

OPT_OUT_PHRASES = frozenset({
    "BAJA", "STOP", "ALTO", "CANCELAR PROMOCIONES", "NO MAS PROMOCIONES", "DESUSCRIBIR",
})
OPT_IN_PHRASES = frozenset({"ALTA", "QUIERO PROMOCIONES"})

OPT_OUT_BUTTON_ID = "promo_baja"
OPT_OUT_BUTTON_TITLE = "No más promociones"
#: Texto largo que el cliente puede teclear (no cabe como etiqueta de botón).
OPT_OUT_TYPED_PHRASE = "Dejar de recibir promociones"
#: Límite de WhatsApp: hasta 3 botones de respuesta por mensaje; 10 filas por lista.
MAX_REPLY_BUTTONS = 3
MAX_LIST_ROWS = 10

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
    if frase in OPT_OUT_PHRASES or frase in (normalize_message(OPT_OUT_BUTTON_TITLE),
                                                normalize_message(OPT_OUT_TYPED_PHRASE)):
        return OPT_OUT
    if frase in OPT_IN_PHRASES:
        return OPT_IN
    return None


class OptOutButtonDoesNotFit(ValueError):
    """El mensaje de marketing ya ocupa todos los botones/filas: sin lugar para la baja."""


def opt_out_button() -> dict:
    return {"id": OPT_OUT_BUTTON_ID, "title": OPT_OUT_BUTTON_TITLE}


def with_opt_out_button(buttons: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Botones de un mensaje de marketing con la baja al final (una sola vez). No
    quita botones del llamador: si ya hay 3 sin la baja, falla."""
    actuales = [dict(b) for b in (buttons or [])]
    if any(b.get("id") == OPT_OUT_BUTTON_ID for b in actuales):
        return actuales
    if len(actuales) >= MAX_REPLY_BUTTONS:
        raise OptOutButtonDoesNotFit(
            "Un mensaje de marketing con 3 botones no deja lugar para «No más promociones»")
    return actuales + [opt_out_button()]


def with_opt_out_row(sections: List[Dict]) -> List[Dict]:
    """Secciones de una lista de marketing con la fila de baja en su propia sección."""
    actuales = [dict(s, rows=[dict(r) for r in (s.get("rows") or [])]) for s in (sections or [])]
    filas = [r for s in actuales for r in s["rows"]]
    if any(r.get("id") == OPT_OUT_BUTTON_ID for r in filas):
        return actuales
    if len(filas) >= MAX_LIST_ROWS:
        raise OptOutButtonDoesNotFit(
            "Una lista de marketing con 10 filas no deja lugar para «No más promociones»")
    return actuales + [{"title": "Promociones", "rows": [opt_out_button()]}]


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
    "OPT_OUT_BUTTON_ID", "OPT_OUT_BUTTON_TITLE", "OPT_OUT_PHRASES", "OPT_OUT_TYPED_PHRASE",
    "OptOutButtonDoesNotFit", "TRANSACTIONAL_KINDS", "category_for",
    "classify_marketing_command", "normalize_message", "opt_out_button",
    "with_opt_out_button", "with_opt_out_row",
]
