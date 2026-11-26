"""407 — bloqueo de sesión por inactividad (SDLC-ARQ-SESS-002).

1. Sincroniza el catálogo de parámetros gobernados: nace la definición
   `security.session.idle_lock_minutes` (30 min por omisión, decisión del
   responsable 2026-11-02). Sin valor guardado rige el de omisión.
2. Siembra `CONFIGURACION.sesion.editar` sólo a ``system_owner`` y ``admin``,
   los roles de acceso total: no amplía lo que nadie podía hacer ya (mismo
   criterio que la 357). Otro rol lo recibe desde Configuración → Usuarios y
   Roles → Permisos.

Sólo agrega filas. Idempotente.

Reversa: borrar las filas `CONFIGURACION`/`sesion.editar` de `rol_permisos`, la
definición `security.session.idle_lock_minutes` de `configuration_definitions`
(y sus valores) y la versión 407 de `schema_migrations`.
"""

from __future__ import annotations

import logging

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.407")

_MODULO = "CONFIGURACION"
_ACCION = "sesion.editar"
_ROLES = ("system_owner", "admin")


def _tabla(conn, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (nombre,)).fetchone() is not None


def run(conn) -> None:
    if _tabla(conn, "configuration_definitions"):
        from backend.application.settings.catalog import sync_configuration_catalog

        sync_configuration_catalog(conn)
    concedidos, omitidos = 0, []
    if _tabla(conn, "roles") and _tabla(conn, "rol_permisos"):
        for rol in _ROLES:
            fila = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?",
                                (rol,)).fetchone()
            if fila is None:
                omitidos.append(rol)
                continue
            rol_id = str(fila[0])
            ya = conn.execute(
                "SELECT 1 FROM rol_permisos WHERE rol_id=? AND upper(modulo)=? AND lower(accion)=?",
                (rol_id, _MODULO, _ACCION)).fetchone()
            if ya is not None:
                continue
            conn.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
                         " VALUES (?,?,?,?,1)", (new_uuid(), rol_id, _MODULO, _ACCION))
            concedidos += 1
    conn.commit()
    logger.info("407: %s permisos de bloqueo de sesión concedidos; roles omitidos: %s",
                concedidos, omitidos or "ninguno")


up = run
