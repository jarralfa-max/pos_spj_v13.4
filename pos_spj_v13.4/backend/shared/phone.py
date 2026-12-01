"""Normalizador E.164 único para el canal WhatsApp y el ERP (SDLC-WA-012).

Meta entrega los números de México como `521XXXXXXXXXX` (con el «1» de móvil
que México retiró en 2019); el ERP los guarda como `XXXXXXXXXX`, `52…` o
`+52 …`. Todos son el mismo teléfono y producen `+52XXXXXXXXXX`. Otros países
conservan su código: `+1 5512345678` NO es `+52 5512345678` aunque compartan
los últimos 10 dígitos.
"""
from __future__ import annotations

import re

_NON_DIGITS = re.compile(r"\D")


def digits_only(phone) -> str:
    if phone is None:
        return ""
    raw = str(phone).strip().lower()
    if raw.startswith("whatsapp:"):
        raw = raw.split("whatsapp:", 1)[1]
    return _NON_DIGITS.sub("", raw)


def to_e164(phone, default_country: str = "MX") -> str:
    """Devuelve el teléfono en E.164 (`+<país><número>`) o "" si está vacío."""
    digits = digits_only(phone)
    if not digits:
        return ""
    if default_country == "MX":
        if digits.startswith("521") and len(digits) == 13:
            return f"+52{digits[3:]}"
        if digits.startswith("52") and len(digits) >= 12:
            return f"+{digits}"
        if len(digits) == 10:
            return f"+52{digits}"
    return f"+{digits}"


def same_phone(a, b, default_country: str = "MX") -> bool:
    """True sólo si los dos normalizan al mismo E.164 (no por sufijo)."""
    left = to_e164(a, default_country)
    return bool(left) and left == to_e164(b, default_country)
