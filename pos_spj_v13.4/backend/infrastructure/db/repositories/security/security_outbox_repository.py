"""Estado de seguridad para la réplica central y su outbox (SDLC-SYNC-006).

Lee el estado ACTUAL de un usuario, un rol o una asignación de rol con ámbito
(lo que `SecurityChangePublisher` convierte en foto) y escribe la fila en
`security_outbox`. Nunca confirma: la transacción es de quien llama, así que
la foto entra o se pierde junto con el cambio que la originó.

Nunca lee `password_hash`, `intentos_fallidos`, `bloqueado_hasta` ni
`locked_reason` (D5): las consultas nombran sus columnas una por una.
"""

from __future__ import annotations

import json

from backend.infrastructure.db.repositories.security.base import SecurityRepositoryBase
from backend.security.permissions.codes import permission_code

OUTBOX_TABLE = "security_outbox"


class SqliteSecurityOutboxRepository(SecurityRepositoryBase):
    def available(self) -> bool:
        """`False` en una base anterior a la migración 485: no hay a dónde publicar."""
        return self._table_exists(OUTBOX_TABLE)

    # ── estado ──────────────────────────────────────────────────────────
    def user(self, user_id: str) -> dict | None:
        fila = self._query_one(
            "SELECT id, usuario, nombre, COALESCE(rol, '') AS rol, sucursal_id,"
            " COALESCE(activo, 1) AS activo FROM usuarios WHERE id=?", (str(user_id),))
        if fila is None:
            return None
        rol = self._query_one("SELECT id FROM roles WHERE lower(trim(nombre))=?",
                              (str(fila["rol"]).strip().lower(),)) if fila["rol"] else None
        fila["role_id"] = None if rol is None else str(rol["id"])
        fila["assigned_branch_ids"] = [
            str(r["sucursal_id"]) for r in self._query(
                "SELECT sucursal_id FROM usuarios_sucursales WHERE usuario_id=?"
                " ORDER BY sucursal_id", (str(user_id),))
            if str(r["sucursal_id"] or "").strip()
        ] if self._table_exists("usuarios_sucursales") else []
        fila["user_overrides"] = self._last_wins(
            "usuario_permisos", "SELECT modulo, accion, permitido FROM usuario_permisos"
            " WHERE usuario_id=? AND COALESCE(modulo,'') != '' AND COALESCE(accion,'') != ''"
            " ORDER BY rowid", (str(user_id),), con_sucursal=False)
        fila["branch_overrides"] = self._last_wins(
            "usuario_sucursal_permisos", "SELECT sucursal_id, modulo, accion, permitido"
            " FROM usuario_sucursal_permisos WHERE usuario_id=? AND COALESCE(modulo,'') != ''"
            " AND COALESCE(accion,'') != '' ORDER BY rowid", (str(user_id),), con_sucursal=True)
        return fila

    def _last_wins(self, tabla: str, sql: str, params: tuple, *, con_sucursal: bool) -> list:
        """Mismo orden que `PermissionQueryService._apply_overrides`: la última
        fila de un código gana (sólo importa en bases anteriores a la 347)."""
        if not self._table_exists(tabla):
            return []
        salida: dict[tuple, bool] = {}
        for r in self._query(sql, params):
            clave = ((str(r["sucursal_id"]),) if con_sucursal else ()) + (
                permission_code(r["modulo"], r["accion"]),)
            salida[clave] = bool(r["permitido"])
        return [(*k, v) for k, v in salida.items()]

    def role(self, role_id: str) -> dict | None:
        fila = self._query_one("SELECT id, nombre, COALESCE(activo, 1) AS activo FROM roles"
                               " WHERE id=?", (str(role_id),))
        if fila is None:
            return None
        fila["granted_codes"] = sorted({
            permission_code(r["modulo"], r["accion"]) for r in self._query(
                "SELECT modulo, accion FROM rol_permisos WHERE rol_id=? AND permitido=1",
                (str(role_id),))})
        return fila

    def assignment(self, assignment_id: str) -> dict | None:
        if not self._table_exists("user_role_assignments"):
            return None
        return self._query_one(
            "SELECT id, user_id, role_id, scope_type, scope_id, valid_from, valid_until,"
            " status, reason, granted_by, created_at, revoked_at, revoked_by, revoke_reason"
            " FROM user_role_assignments WHERE id=?", (str(assignment_id),))

    def all_ids(self) -> dict[str, list[str]]:
        """Ids de todos los agregados, para el inventario inicial."""
        asignaciones = ([r["id"] for r in self._query(
            "SELECT id FROM user_role_assignments ORDER BY created_at, id")]
            if self._table_exists("user_role_assignments") else [])
        return {"roles": [r["id"] for r in self._query("SELECT id FROM roles ORDER BY id")],
                "users": [r["id"] for r in self._query("SELECT id FROM usuarios ORDER BY id")],
                "assignments": asignaciones}

    # ── outbox ──────────────────────────────────────────────────────────
    def last_event_id(self, aggregate_type: str, entity_id: str) -> str | None:
        """`event_id` de la última foto de ese agregado que ESTA estación
        escribió (DV3: `base_event_id`)."""
        fila = self._query_one(
            f"SELECT payload_json FROM {OUTBOX_TABLE} WHERE aggregate_type=? AND entity_id=?"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1", (aggregate_type, str(entity_id)))
        if fila is None:
            return None
        try:
            return json.loads(fila["payload_json"]).get("event_id")
        except (TypeError, ValueError):
            return None

    def append(self, *, row_id: str, event_name: str, aggregate_type: str, entity_id: str,
               envelope: dict, operation_id: str, created_at: str, status: str) -> None:
        self._conn.execute(
            f"INSERT INTO {OUTBOX_TABLE} (id, event_name, aggregate_type, entity_id,"
            " payload_json, operation_id, created_at, status) VALUES (?,?,?,?,?,?,?,?)",
            (row_id, event_name, aggregate_type, str(entity_id),
             json.dumps(envelope, sort_keys=True, ensure_ascii=False), operation_id,
             created_at, status))


__all__ = ["OUTBOX_TABLE", "SqliteSecurityOutboxRepository"]
