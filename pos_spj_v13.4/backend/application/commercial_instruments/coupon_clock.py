"""Reloj de vigencia de cupones (SDLC-LOY-001, decisión 2026-11-19): el instante
actual en la zona horaria del negocio. La zona sale de la configuración
(perfil de sucursal → perfil de empresa); sin configuración,
``America/Mexico_City``. Reutiliza el mismo lector de zona que el reloj de
negocio de RR. HH., para no tener dos reglas de dónde vive la zona.
"""

from __future__ import annotations

from datetime import datetime

from backend.shared.business_dates import resolve_timezone


def business_timezone(connection, branch_id: str | None = None):
    from backend.infrastructure.db.repositories.hr.support_repositories import (
        HRCalendarRepository,
    )
    return resolve_timezone(HRCalendarRepository(connection).timezone_name(branch_id))


def local_now(connection, branch_id: str | None = None, *, at=None) -> datetime:
    """Ahora (o ``at``: ISO o ``datetime``) en la hora local del negocio. Un
    ``at`` sin zona se toma como hora local."""
    zone = business_timezone(connection, branch_id)
    if at is None:
        return datetime.now(zone)
    try:
        moment = at if isinstance(at, datetime) else datetime.fromisoformat(
            str(at).strip().replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(zone)
    return moment.replace(tzinfo=zone) if moment.tzinfo is None else moment.astimezone(zone)
