"""Lectura de la réplica central de seguridad EN UN INSTANTE (SDLC-SYNC-006).

`CentralPermissionRepository(reader, as_of)` implementa el MISMO puerto de
lectura que `SqlitePermissionRepository` (`user_role_name`, `user_is_active`,
`role_id_for_name`, `role_permission_codes`, `user_overrides`,
`branch_overrides`, `home_branch_id`, `assigned_branch_ids`,
`role_assignments`, `site_ids_under`), pero cada método lee las versiones
VIGENTES en `as_of`. Así `PermissionQueryService` resuelve en el central con su
misma regla de precedencia, sin reescribirla.

El lector de versiones es un puerto: `PostgresSecurityVersionReader` (p008) en
producción y el puerto en memoria en las pruebas. Expone
`security_version_at(kind, id, at)`, `security_versions_at(kind, at)`,
`org_units_available()`, `org_site_ids_under(unit_id)` y `org_unit_type(unit_id)`.

Dos decisiones:

* Las asignaciones de rol se filtran AQUÍ por su vigencia en la fecha de
  `as_of` (UTC) y se entregan sin fechas: `AccessScopeResolver` evalúa la
  vigencia con la fecha de HOY y, sin este filtro, una asignación vencida
  después de `as_of` desaparecería de una consulta del pasado.
* El árbol de unidades es el ACTUAL (`central_org_units` no guarda historia,
  DV5): una región que cambió de sucursales después de `as_of` se evalúa con sus
  sucursales de hoy. Limitación documentada.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Mapping

from backend.domain.organization.role_assignment import effective_on
from backend.security.permissions.codes import permission_code

USER, ROLE, ROLE_ASSIGNMENT = "USER", "ROLE", "ROLE_ASSIGNMENT"


def _date(valor) -> date | None:
    return date.fromisoformat(str(valor)[:10]) if valor else None


class CentralPermissionRepository:
    def __init__(self, reader, as_of: datetime) -> None:
        self._reader = reader
        self._at = as_of
        #: Versiones leídas: `{(kind, aggregate_id): event_id}` (la consulta las reporta).
        self.used: dict[tuple[str, str], str] = {}
        #: Nombre → id de los roles que ya resolvió esta consulta: dos roles propios
        #: con el mismo nombre (SECURITY_IDENTITY_COLLISION) no se confunden.
        self._names: dict[str, str] = {}

    # ── versiones ────────────────────────────────────────────────────────
    def _version(self, kind: str, aggregate_id: str | None) -> Mapping[str, Any] | None:
        if not aggregate_id:
            return None
        fila = self._reader.security_version_at(kind, str(aggregate_id), self._at)
        if fila is not None:
            self.used[(kind, str(aggregate_id))] = str(fila["event_id"])
        return fila

    def _snapshot(self, kind: str, aggregate_id: str | None) -> dict | None:
        fila = self._version(kind, aggregate_id)
        return None if fila is None else dict(fila["snapshot"])

    def _role_name(self, role_id: str | None) -> str | None:
        rol = self._snapshot(ROLE, role_id)
        if rol is None:
            return None
        nombre = str(rol.get("name") or "")
        self._names.setdefault(nombre.strip().lower(), str(role_id))
        return nombre

    def has_user(self, user_id: str) -> bool:
        return self._version(USER, user_id) is not None

    # ── puerto de `SqlitePermissionRepository` ───────────────────────────
    def user_role_name(self, user_id: str) -> str | None:
        usuario = self._snapshot(USER, str(user_id).strip())
        if usuario is None:
            return None
        return self._role_name(usuario.get("role_id")) or ""

    def user_is_active(self, user_id: str) -> bool:
        usuario = self._snapshot(USER, str(user_id).strip())
        return bool(usuario and usuario.get("active"))

    def role_id_for_name(self, role_name: str) -> str | None:
        clave = str(role_name or "").strip().lower()
        if clave in self._names:
            return self._names[clave]
        candidatos = {str(v["snapshot"].get("role_id")) for v in
                      self._reader.security_versions_at(ROLE, self._at)
                      if str(v["snapshot"].get("name") or "").strip().lower() == clave}
        # Ambiguo (dos roles propios con el mismo nombre) → no concede (falla cerrado).
        return candidatos.pop() if len(candidatos) == 1 else None

    def role_permission_codes(self, role_id: str) -> frozenset[str]:
        rol = self._snapshot(ROLE, role_id)
        if rol is None:
            return frozenset()
        return frozenset(permission_code(*str(c).split(".", 1))
                         for c in rol.get("granted_codes") or () if "." in str(c))

    def user_overrides(self, user_id: str) -> tuple[tuple[str, bool], ...]:
        usuario = self._snapshot(USER, str(user_id).strip()) or {}
        return tuple((str(o["code"]), bool(o["granted"]))
                     for o in usuario.get("user_overrides") or ())

    def branch_overrides(self, user_id: str, branch_id: str) -> tuple[tuple[str, bool], ...]:
        usuario = self._snapshot(USER, str(user_id).strip()) or {}
        return tuple((str(o["code"]), bool(o["granted"]))
                     for o in usuario.get("branch_overrides") or ()
                     if str(o["branch_id"]) == str(branch_id).strip())

    def home_branch_id(self, user_id: str) -> str | None:
        usuario = self._snapshot(USER, str(user_id).strip()) or {}
        return str(usuario.get("home_branch_id") or "").strip() or None

    def assigned_branch_ids(self, user_id: str) -> tuple[str, ...]:
        usuario = self._snapshot(USER, str(user_id).strip()) or {}
        return tuple(str(b) for b in usuario.get("assigned_branch_ids") or () if b)

    def role_assignments(self, user_id: str) -> tuple[dict, ...]:
        dia = self._at.date()
        salida = []
        for fila in self._reader.security_versions_at(ROLE_ASSIGNMENT, self._at):
            a = fila["snapshot"]
            if str(a.get("user_id")) != str(user_id).strip() or a.get("status") != "ACTIVE":
                continue
            if not effective_on(_date(a.get("valid_from")), _date(a.get("valid_until")), dia):
                continue
            self.used[(ROLE_ASSIGNMENT, str(a["assignment_id"]))] = str(fila["event_id"])
            nombre = self._role_name(a.get("role_id"))
            if nombre is None:
                continue   # el rol no tenía versión en ese instante: no concede
            salida.append({"id": a["assignment_id"], "role_name": nombre,
                           "scope_type": a["scope_type"], "scope_id": a["scope_id"],
                           "valid_from": None, "valid_until": None})
        return tuple(sorted(salida, key=lambda r: str(r["id"])))

    def site_ids_under(self, unit_id: str) -> frozenset[str] | None:
        if not self._reader.org_units_available():
            return None
        return frozenset(self._reader.org_site_ids_under(str(unit_id)))

    def org_unit_type(self, unit_id: str) -> str | None:
        return self._reader.org_unit_type(str(unit_id))


class PostgresSecurityVersionReader:
    """Lector de `central_security_versions` (p008) y `central_org_units` (p005)."""

    _COLS = "aggregate_id, version, event_id, effective_from, effective_to, snapshot, restrictive"

    def __init__(self, connection: Any) -> None:
        self._conn = connection

    @staticmethod
    def _row(f) -> dict:
        return {"aggregate_id": str(f[0]), "version": int(f[1]), "event_id": str(f[2]),
                "effective_from": f[3], "effective_to": f[4],
                "snapshot": f[5] if isinstance(f[5], dict) else json.loads(f[5]),
                "restrictive": bool(f[6])}

    def security_version_at(self, kind: str, aggregate_id: str, at: datetime):
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT {self._COLS} FROM central_security_versions"
                        " WHERE kind = %s AND aggregate_id = %s AND effective_from <= %s"
                        " AND (effective_to IS NULL OR %s < effective_to)"
                        " ORDER BY version DESC LIMIT 1", (kind, aggregate_id, at, at))
            fila = cur.fetchone()
        return None if fila is None else self._row(fila)

    def security_versions_at(self, kind: str, at: datetime) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT {self._COLS} FROM central_security_versions"
                        " WHERE kind = %s AND effective_from <= %s"
                        " AND (effective_to IS NULL OR %s < effective_to)", (kind, at, at))
            return [self._row(f) for f in cur.fetchall()]

    def org_units_available(self) -> bool:
        with self._conn.cursor() as cur:
            cur.execute("SELECT EXISTS (SELECT 1 FROM central_org_units)")
            return bool(cur.fetchone()[0])

    def org_site_ids_under(self, unit_id: str) -> frozenset[str]:
        with self._conn.cursor() as cur:
            cur.execute(
                """WITH RECURSIVE down(id, depth) AS (
                       SELECT unit_id, 0 FROM central_org_units WHERE unit_id = %s
                       UNION ALL SELECT u.unit_id, down.depth + 1 FROM central_org_units u
                       JOIN down ON u.parent_id = down.id WHERE down.depth < 64)
                   SELECT u.unit_id FROM down JOIN central_org_units u ON u.unit_id = down.id
                   WHERE u.unit_type <> 'REGION' AND u.status = 'ACTIVE'""", (unit_id,))
            return frozenset(str(f[0]) for f in cur.fetchall())

    def org_unit_type(self, unit_id: str) -> str | None:
        with self._conn.cursor() as cur:
            cur.execute("SELECT unit_type FROM central_org_units WHERE unit_id = %s",
                        (unit_id,))
            fila = cur.fetchone()
        return None if fila is None else str(fila[0])


__all__ = ["CentralPermissionRepository", "PostgresSecurityVersionReader"]
