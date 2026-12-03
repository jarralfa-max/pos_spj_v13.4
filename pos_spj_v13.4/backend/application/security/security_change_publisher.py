"""Publica la foto de un agregado de seguridad en `security_outbox`
(SDLC-SYNC-006, Slice 7).

Lo llama el orquestador de cada escritor de seguridad (servicio o caso de uso),
nunca el repositorio, igual que `org_unit_repository.emit`. Escribe en la
conexión del llamador y NO confirma: si la transacción del cambio se revierte,
la foto se va con ella (criterio 1).

El sobre es el canónico de siempre (`event_id`, `operation_id`, `entity_id` =
id del agregado, `user_id` = actor, `timestamp`) con este payload::

    {"snapshot": {...}, "base_event_id": <uuid|null>, "changed_at": "<ISO UTC>",
     "baseline": false, "baseline_run_id": null}

`base_event_id` (DV3) es el `event_id` de la última foto de ese agregado que
ESTA estación publicó: la estación todavía no conoce las versiones del
central (la bajada es SDLC-ARQ-SYNC-003). El central abre
`SECURITY_CONCURRENT_CHANGE` si no coincide con el de su versión vigente.

Un id que no es UUIDv7 (instalaciones sin el corte de identidad) no se puede
proyectar en el central: la fila queda con estado `LEGACY_USER_ID` (o
`LEGACY_ROLE_ID`) y el motor de replicación no la sube.

Nunca publica contraseñas ni bloqueos por contraseña (D5, DV1): la foto se
valida con `assert_no_forbidden` antes de escribirse.
"""

from __future__ import annotations

from datetime import datetime, timezone

from backend.domain.security.events import SecurityEvents
from backend.domain.security.replication_snapshot import (
    RoleAssignmentSnapshot,
    RoleSnapshot,
    UserSecuritySnapshot,
    assert_no_forbidden,
)
from backend.infrastructure.db.repositories.security.security_outbox_repository import (
    SqliteSecurityOutboxRepository,
)
from backend.shared.ids import is_uuidv7, new_uuid

USER_EVENT = SecurityEvents.USER_SNAPSHOT
ROLE_EVENT = SecurityEvents.ROLE_SNAPSHOT
ASSIGNMENT_EVENT = SecurityEvents.ROLE_ASSIGNMENT_SNAPSHOT
#: `aggregate_type` de cada fila del outbox (en el central: `security.<tipo>`).
USER_AGGREGATE = "user"
ROLE_AGGREGATE = "role"
ASSIGNMENT_AGGREGATE = "role_assignment"

PENDING = "PENDING"
LEGACY_USER_ID = "LEGACY_USER_ID"
LEGACY_ROLE_ID = "LEGACY_ROLE_ID"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class SecurityChangePublisher:
    def __init__(self, connection, *, clock=_utcnow) -> None:
        self._repo = SqliteSecurityOutboxRepository(connection)
        self._clock = clock

    def available(self) -> bool:
        """`False` en una base anterior a la migración 485."""
        return self._repo.available()

    def aggregate_ids(self) -> dict[str, list[str]]:
        """`{"roles", "users", "assignments"}`: ids de todo, para el inventario inicial."""
        return self._repo.all_ids()

    # ── fotos ───────────────────────────────────────────────────────────
    def user_snapshot(self, user_id: str) -> UserSecuritySnapshot:
        fila = self._repo.user(user_id)
        if fila is None:
            raise LookupError(f"El usuario {user_id} no existe")
        return UserSecuritySnapshot(
            user_id=str(fila["id"]), username=str(fila["usuario"] or ""),
            name=str(fila["nombre"] or ""), role_id=fila["role_id"],
            home_branch_id=(str(fila["sucursal_id"]).strip() or None)
            if fila["sucursal_id"] else None,
            assigned_branch_ids=frozenset(fila["assigned_branch_ids"]),
            active=int(fila["activo"]) == 1,
            user_overrides=tuple(sorted(fila["user_overrides"])),
            branch_overrides=tuple(sorted(fila["branch_overrides"])))

    def role_snapshot(self, role_id: str) -> RoleSnapshot:
        fila = self._repo.role(role_id)
        if fila is None:
            raise LookupError(f"El rol {role_id} no existe")
        return RoleSnapshot(role_id=str(fila["id"]), name=str(fila["nombre"] or ""),
                            active=int(fila["activo"]) == 1,
                            granted_codes=frozenset(fila["granted_codes"]))

    def assignment_snapshot(self, assignment_id: str) -> RoleAssignmentSnapshot:
        fila = self._repo.assignment(assignment_id)
        if fila is None:
            raise LookupError(f"La asignación {assignment_id} no existe")
        return RoleAssignmentSnapshot(
            assignment_id=str(fila["id"]), user_id=str(fila["user_id"]),
            role_id=str(fila["role_id"]), scope_type=str(fila["scope_type"]),
            scope_id=str(fila["scope_id"]), valid_from=fila["valid_from"],
            valid_until=fila["valid_until"], status=str(fila["status"]),
            reason=str(fila["reason"] or ""), granted_by=fila["granted_by"],
            created_at=fila["created_at"], revoked_at=fila["revoked_at"],
            revoked_by=fila["revoked_by"], revoke_reason=fila["revoke_reason"])

    # ── publicar ────────────────────────────────────────────────────────
    def publish_user(self, user_id: str, *, actor: str | None = None,
                     operation_id: str | None = None,
                     baseline_run_id: str | None = None) -> str | None:
        if not self._repo.available():
            return None
        foto = self.user_snapshot(user_id)
        estado = PENDING if is_uuidv7(foto.user_id) else LEGACY_USER_ID
        return self._append(USER_EVENT, USER_AGGREGATE, foto, estado, actor, operation_id,
                            baseline_run_id)

    def publish_role(self, role_id: str, *, actor: str | None = None,
                     operation_id: str | None = None,
                     baseline_run_id: str | None = None) -> str | None:
        if not self._repo.available():
            return None
        foto = self.role_snapshot(role_id)
        estado = PENDING if is_uuidv7(foto.role_id) else LEGACY_ROLE_ID
        return self._append(ROLE_EVENT, ROLE_AGGREGATE, foto, estado, actor, operation_id,
                            baseline_run_id)

    def publish_assignment(self, assignment_id: str, *, actor: str | None = None,
                           operation_id: str | None = None,
                           baseline_run_id: str | None = None) -> str | None:
        if not self._repo.available():
            return None
        foto = self.assignment_snapshot(assignment_id)
        if not is_uuidv7(foto.user_id):
            estado = LEGACY_USER_ID
        elif not is_uuidv7(foto.role_id) or not is_uuidv7(foto.assignment_id):
            estado = LEGACY_ROLE_ID
        else:
            estado = PENDING
        return self._append(ASSIGNMENT_EVENT, ASSIGNMENT_AGGREGATE, foto, estado, actor,
                            operation_id, baseline_run_id)

    def _append(self, event_name: str, aggregate_type: str, foto, estado: str,
                actor: str | None, operation_id: str | None,
                baseline_run_id: str | None) -> str:
        ahora = self._clock()
        payload = {"snapshot": foto.to_dict(),
                   "base_event_id": self._repo.last_event_id(aggregate_type,
                                                             foto.aggregate_id),
                   "changed_at": ahora, "baseline": baseline_run_id is not None,
                   "baseline_run_id": baseline_run_id}
        assert_no_forbidden(payload)
        evento = {"event_id": new_uuid(), "event_name": event_name,
                  "operation_id": operation_id or new_uuid(), "entity_id": foto.aggregate_id,
                  "branch_id": None, "user_id": actor or None, "timestamp": ahora,
                  "payload": payload}
        self._repo.append(row_id=new_uuid(), event_name=event_name,
                          aggregate_type=aggregate_type, entity_id=foto.aggregate_id,
                          envelope=evento, operation_id=evento["operation_id"],
                          created_at=ahora, status=estado)
        return evento["event_id"]


__all__ = ["ASSIGNMENT_AGGREGATE", "ASSIGNMENT_EVENT", "LEGACY_ROLE_ID", "LEGACY_USER_ID",
           "PENDING", "ROLE_AGGREGATE", "ROLE_EVENT", "SecurityChangePublisher",
           "USER_AGGREGATE", "USER_EVENT"]
