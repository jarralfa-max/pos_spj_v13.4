"""CouponValidityPolicy — la ÚNICA regla de vigencia de un cupón (SDLC-LOY-001,
decisión del responsable 2026-11-19: «hora local en el POS y en el barrido»).

Se evalúa en la hora LOCAL del negocio, no en UTC:

* ``valid_to``/``valid_from`` sólo con fecha («2026-11-19»): el cupón sirve TODO
  ese día local (antes, comparado contra UTC, en México dejaba de servir a las
  18:00);
* con hora y zona: se compara el instante;
* con hora sin zona: la hora se toma como local (contrato de captura manual,
  igual que ``backend.shared.business_dates.as_aware``).

Pura: recibe el instante actual ya con su zona; quien llama resuelve la zona del
negocio (``application.commercial_instruments.coupon_clock``).
"""

from __future__ import annotations

from datetime import date, datetime

VALID = "VALID"
NOT_YET = "NOT_YET"
EXPIRED = "EXPIRED"


def _parse(value) -> date | datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) == 10:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _aware(moment: datetime, now: datetime) -> datetime:
    return moment.replace(tzinfo=now.tzinfo) if moment.tzinfo is None else moment


def coupon_validity(valid_from, valid_to, now: datetime) -> str:
    """``now`` debe traer zona (la local del negocio)."""
    if now.tzinfo is None:
        raise ValueError("coupon_validity requiere un instante con zona horaria")
    today = now.date()
    start = _parse(valid_from)
    if isinstance(start, datetime):
        if now < _aware(start, now):
            return NOT_YET
    elif isinstance(start, date) and today < start:
        return NOT_YET
    end = _parse(valid_to)
    if isinstance(end, datetime):
        if now > _aware(end, now):
            return EXPIRED
    elif isinstance(end, date) and today > end:
        return EXPIRED
    return VALID


def is_expired(valid_to, now: datetime) -> bool:
    return coupon_validity(None, valid_to, now) == EXPIRED
