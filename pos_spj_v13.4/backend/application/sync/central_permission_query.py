"""«¿El usuario U tenía el permiso P en la sucursal S en el instante T?»
(SDLC-SYNC-006, Slice 7; la usa SDLC-SEC-007 por cada evento).

Construye `PermissionQueryService(CentralPermissionRepository(reader, T))` y
reutiliza `explain_permissions`: la regla de precedencia (rol → usuario →
sucursal, la más específica gana; un rol de acceso total da `*`) es la MISMA
del escritorio y no se reescribe aquí.

* `UNKNOWN`: el central no tiene versión del usuario en T. Nunca concede por
  falta de datos.
* `DENIED`: el usuario estaba inactivo en T (una baja no autoriza, como en
  SDLC-SEC-002) o la resolución no le da el permiso.
* `GRANTED`: la resolución se lo da.

`explanation` dice qué capa decidió y `versions` el `event_id` de cada versión
leída (usuario, roles, asignaciones).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

from backend.application.security.permission_query_service import (
    PermissionQueryService,
    explain_permissions,
)
from backend.infrastructure.central.security_permission_repository import (
    CentralPermissionRepository,
)

GRANTED = "GRANTED"
DENIED = "DENIED"
UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class CentralPermissionDecision:
    status: str
    explanation: Mapping[str, Any] = field(default_factory=dict)
    versions: Mapping[str, str] = field(default_factory=dict)

    @property
    def granted(self) -> bool:
        return self.status == GRANTED


class CentralPermissionQuery:
    def __init__(self, reader) -> None:
        self._reader = reader

    def has_permission(self, user_id: str, code: str, branch_id: str | None,
                       at: datetime) -> CentralPermissionDecision:
        instante = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        repo = CentralPermissionRepository(self._reader, instante)
        if not repo.has_user(user_id):
            return CentralPermissionDecision(
                UNKNOWN, {"origin": "SIN_VERSION_DEL_USUARIO", "at": instante.isoformat()},
                _versions(repo))
        if not repo.user_is_active(user_id):
            return CentralPermissionDecision(
                DENIED, {"origin": "USUARIO_INACTIVO", "at": instante.isoformat()},
                _versions(repo))
        servicio = PermissionQueryService(repo)
        explicacion = explain_permissions(servicio, user_id, [code], branch_id)[code]
        roles = servicio.roles_for(user_id, branch_id)
        return CentralPermissionDecision(
            GRANTED if explicacion.effective else DENIED,
            {"origin": explicacion.origin, "role": explicacion.role,
             "user": explicacion.user, "branch": explicacion.branch,
             "restores_denial": explicacion.restores_denial, "roles": list(roles),
             "at": instante.isoformat()},
            _versions(repo))


def _versions(repo: CentralPermissionRepository) -> dict[str, str]:
    return {f"{kind}:{agg}": event for (kind, agg), event in sorted(repo.used.items())}


__all__ = ["CentralPermissionDecision", "CentralPermissionQuery", "DENIED", "GRANTED",
           "UNKNOWN"]
