"""Fotos de seguridad que viajan al servidor central (SDLC-SYNC-006, Slice 7).

Tres agregados conceden o quitan un permiso (`permission_query_service.py`):

* **Usuario** — rol principal (por id), sucursal propia, sucursales asignadas,
  si está activo y sus excepciones por usuario y por sucursal (`permitido`).
* **Rol** — nombre, si está activo y los códigos `MODULO.accion` concedidos.
* **Asignación de rol con ámbito** — la fila completa de
  `user_role_assignments`, con vigencia, estado y quién la otorgó o revocó.

Cada foto es COMPLETA e inmutable: el central guarda versiones, no difs.

Lo que nunca sale de la estación (D5): `password_hash`, `intentos_fallidos`,
`bloqueado_hasta` y `locked_reason`. `from_dict` y `assert_no_forbidden`
rechazan cualquier foto que los traiga, a cualquier profundidad. El bloqueo por
contraseña tampoco viaja (DV1): el usuario lleva `active`, no el bloqueo.

`merge_restrictive(a, b)` es la regla del caso 7 del spec: mientras el
administrador resuelve un cambio concurrente rige lo MÁS RESTRICTIVO de las dos
versiones, nunca simplemente la última.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping

#: Campos que nunca se replican (D5, DV1).
FORBIDDEN_FIELDS: frozenset[str] = frozenset({
    "password_hash", "intentos_fallidos", "bloqueado_hasta", "locked_reason"})

USER = "USER"
ROLE = "ROLE"
ROLE_ASSIGNMENT = "ROLE_ASSIGNMENT"
KINDS = (USER, ROLE, ROLE_ASSIGNMENT)


class SnapshotError(ValueError):
    """La foto está incompleta o trae un campo prohibido."""


def assert_no_forbidden(data: Any, *, path: str = "") -> None:
    """Falla si `data` contiene, a cualquier profundidad, un campo prohibido."""
    if isinstance(data, Mapping):
        for clave, valor in data.items():
            if str(clave) in FORBIDDEN_FIELDS:
                raise SnapshotError(f"La foto trae el campo prohibido {path}{clave}")
            assert_no_forbidden(valor, path=f"{path}{clave}.")
    elif isinstance(data, (list, tuple)):
        for valor in data:
            assert_no_forbidden(valor, path=path)


def _req(data: Mapping[str, Any], campo: str) -> str:
    valor = data.get(campo)
    if valor in (None, ""):
        raise SnapshotError(f"La foto no trae {campo}")
    return str(valor)


def _opt(valor: Any) -> str | None:
    return None if valor in (None, "") else str(valor)


# ── usuario ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class UserSecuritySnapshot:
    user_id: str
    username: str
    name: str
    #: Rol principal POR ID (renombrar un rol no obliga a republicar usuarios).
    #: `None` = el rol del usuario no corresponde a ninguna fila de `roles`.
    role_id: str | None
    home_branch_id: str | None
    assigned_branch_ids: frozenset[str]
    active: bool
    #: `(codigo, concedido)` en todas las sucursales.
    user_overrides: tuple[tuple[str, bool], ...] = ()
    #: `(sucursal, codigo, concedido)` en una sucursal.
    branch_overrides: tuple[tuple[str, str, bool], ...] = ()

    kind = USER

    @property
    def aggregate_id(self) -> str:
        return self.user_id

    def to_dict(self) -> dict:
        return {"user_id": self.user_id, "username": self.username, "name": self.name,
                "role_id": self.role_id, "home_branch_id": self.home_branch_id,
                "assigned_branch_ids": sorted(self.assigned_branch_ids),
                "active": self.active,
                "user_overrides": [{"code": c, "granted": g}
                                   for c, g in sorted(self.user_overrides)],
                "branch_overrides": [{"branch_id": b, "code": c, "granted": g}
                                     for b, c, g in sorted(self.branch_overrides)]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "UserSecuritySnapshot":
        assert_no_forbidden(data)
        try:
            return cls(
                user_id=_req(data, "user_id"), username=_req(data, "username"),
                name=str(data.get("name") or ""), role_id=_opt(data.get("role_id")),
                home_branch_id=_opt(data.get("home_branch_id")),
                assigned_branch_ids=frozenset(str(b) for b in data.get("assigned_branch_ids")
                                              or () if b),
                active=_bool(data, "active"),
                user_overrides=tuple(sorted((str(o["code"]), bool(o["granted"]))
                                            for o in data.get("user_overrides") or ())),
                branch_overrides=tuple(sorted(
                    (str(o["branch_id"]), str(o["code"]), bool(o["granted"]))
                    for o in data.get("branch_overrides") or ())))
        except (KeyError, TypeError) as exc:
            raise SnapshotError(f"Foto de usuario mal formada: {exc}") from exc


# ── rol ─────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class RoleSnapshot:
    role_id: str
    name: str
    active: bool
    #: Códigos concedidos en forma de almacenamiento (`MODULO.accion`).
    granted_codes: frozenset[str]

    kind = ROLE

    @property
    def aggregate_id(self) -> str:
        return self.role_id

    def to_dict(self) -> dict:
        return {"role_id": self.role_id, "name": self.name, "active": self.active,
                "granted_codes": sorted(self.granted_codes)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RoleSnapshot":
        assert_no_forbidden(data)
        try:
            return cls(role_id=_req(data, "role_id"), name=_req(data, "name"),
                       active=_bool(data, "active"),
                       granted_codes=frozenset(str(c) for c in data.get("granted_codes") or ()))
        except TypeError as exc:
            raise SnapshotError(f"Foto de rol mal formada: {exc}") from exc


# ── asignación de rol con ámbito ────────────────────────────────────────────
_SCOPES = frozenset({"COMPANY", "ORG_UNIT"})
_STATUSES = frozenset({"ACTIVE", "REVOKED"})


@dataclass(frozen=True)
class RoleAssignmentSnapshot:
    assignment_id: str
    user_id: str
    role_id: str
    scope_type: str
    scope_id: str
    valid_from: str | None
    valid_until: str | None
    status: str
    reason: str
    granted_by: str | None = None
    created_at: str | None = None
    revoked_at: str | None = None
    revoked_by: str | None = None
    revoke_reason: str | None = None

    kind = ROLE_ASSIGNMENT

    def __post_init__(self) -> None:
        if self.scope_type not in _SCOPES:
            raise SnapshotError(f"Ámbito inválido: {self.scope_type!r}")
        if self.status not in _STATUSES:
            raise SnapshotError(f"Estado inválido: {self.status!r}")

    @property
    def aggregate_id(self) -> str:
        return self.assignment_id

    def to_dict(self) -> dict:
        return {"assignment_id": self.assignment_id, "user_id": self.user_id,
                "role_id": self.role_id, "scope_type": self.scope_type,
                "scope_id": self.scope_id, "valid_from": self.valid_from,
                "valid_until": self.valid_until, "status": self.status, "reason": self.reason,
                "granted_by": self.granted_by, "created_at": self.created_at,
                "revoked_at": self.revoked_at, "revoked_by": self.revoked_by,
                "revoke_reason": self.revoke_reason}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RoleAssignmentSnapshot":
        assert_no_forbidden(data)
        return cls(assignment_id=_req(data, "assignment_id"), user_id=_req(data, "user_id"),
                   role_id=_req(data, "role_id"), scope_type=_req(data, "scope_type"),
                   scope_id=_req(data, "scope_id"),
                   valid_from=_opt(data.get("valid_from")),
                   valid_until=_opt(data.get("valid_until")), status=_req(data, "status"),
                   reason=str(data.get("reason") or ""),
                   granted_by=_opt(data.get("granted_by")),
                   created_at=_opt(data.get("created_at")),
                   revoked_at=_opt(data.get("revoked_at")),
                   revoked_by=_opt(data.get("revoked_by")),
                   revoke_reason=_opt(data.get("revoke_reason")))


SecuritySnapshot = UserSecuritySnapshot | RoleSnapshot | RoleAssignmentSnapshot

_BY_KIND = {USER: UserSecuritySnapshot, ROLE: RoleSnapshot,
            ROLE_ASSIGNMENT: RoleAssignmentSnapshot}


def snapshot_from_dict(kind: str, data: Mapping[str, Any]) -> SecuritySnapshot:
    try:
        clase = _BY_KIND[kind]
    except KeyError as exc:
        raise SnapshotError(f"Tipo de foto desconocido: {kind!r}") from exc
    return clase.from_dict(data)


def _bool(data: Mapping[str, Any], campo: str) -> bool:
    if campo not in data or data[campo] is None:
        raise SnapshotError(f"La foto no trae {campo}")
    return bool(data[campo])


# ── lo más restrictivo de dos versiones (caso 7) ────────────────────────────
def _merge_overrides(a, b) -> tuple:
    """Por clave: una revocación gana; una concesión sólo sobrevive si las dos
    versiones la tienen. Sin fila, el permiso es el del rol: quitar una
    concesión que sólo una versión trae nunca concede más que esa versión."""
    da, db = {k[:-1]: k[-1] for k in a}, {k[:-1]: k[-1] for k in b}
    salida = []
    for clave in sorted(set(da) | set(db)):
        valores = [d[clave] for d in (da, db) if clave in d]
        if not all(valores):
            salida.append((*clave, False))
        elif len(valores) == 2:
            salida.append((*clave, True))
    return tuple(salida)


def _later(a: str | None, b: str | None) -> str | None:
    return max((v for v in (a, b) if v), default=None)


def _earlier(a: str | None, b: str | None) -> str | None:
    return min((v for v in (a, b) if v), default=None)


def merge_restrictive(a: SecuritySnapshot, b: SecuritySnapshot) -> SecuritySnapshot:
    """La versión que rige mientras se resuelve un conflicto: nunca concede
    más que ninguna de las dos.

    * Usuario: inactivo gana; sucursales asignadas = intersección; sucursal
      propia o rol principal distintos → ninguno (sin rol principal no hay
      permisos de rol); excepciones con `_merge_overrides`.
    * Rol: inactivo gana; códigos = intersección; el nombre es el de `a` (la
      versión vigente): un nombre no se inventa.
    * Asignación: revocada gana; vigencia = intersección; si cambian usuario,
      rol o ámbito, queda revocada.
    """
    if type(a) is not type(b) or a.aggregate_id != b.aggregate_id:
        raise SnapshotError("Sólo se combinan dos versiones del mismo agregado")
    if isinstance(a, UserSecuritySnapshot):
        return replace(
            a, active=a.active and b.active,
            role_id=a.role_id if a.role_id == b.role_id else None,
            home_branch_id=a.home_branch_id if a.home_branch_id == b.home_branch_id else None,
            assigned_branch_ids=a.assigned_branch_ids & b.assigned_branch_ids,
            user_overrides=_merge_overrides(a.user_overrides, b.user_overrides),
            branch_overrides=_merge_overrides(a.branch_overrides, b.branch_overrides))
    if isinstance(a, RoleSnapshot):
        return replace(a, active=a.active and b.active,
                       granted_codes=a.granted_codes & b.granted_codes)
    mismo = (a.user_id, a.role_id, a.scope_type, a.scope_id) == (
        b.user_id, b.role_id, b.scope_type, b.scope_id)
    revocada = a.status == "REVOKED" or b.status == "REVOKED" or not mismo
    base = a if a.status == "REVOKED" or b.status != "REVOKED" else b
    return replace(
        base, valid_from=_later(a.valid_from, b.valid_from),
        valid_until=_earlier(a.valid_until, b.valid_until),
        status="REVOKED" if revocada else "ACTIVE",
        revoked_at=base.revoked_at if revocada else None)


__all__ = ["FORBIDDEN_FIELDS", "KINDS", "ROLE", "ROLE_ASSIGNMENT", "RoleAssignmentSnapshot",
           "RoleSnapshot", "SecuritySnapshot", "SnapshotError", "USER", "UserSecuritySnapshot",
           "assert_no_forbidden", "merge_restrictive", "snapshot_from_dict"]
