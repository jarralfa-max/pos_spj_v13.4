"""415 — permisos granulares de Activos (SDLC-ASSET-006).

Los 83 códigos ``ACTIVOS.*`` (``backend/application/assets/permissions.py``)
estaban en el catálogo —otorgables— pero ninguna migración los otorgaba: en la
base real ``rol_permisos`` no tenía filas de ACTIVOS y sólo ``system_owner``
entraba, por el comodín.

Decisión del responsable (2026-11-02): «igual que Finanzas». Finanzas (333)
siembra todos sus códigos sólo en ``system_owner`` y ``admin`` y no crea roles.
Esta migración hace lo mismo con Activos: no crea los roles de §82 y no abre el
módulo a gerente ni a otros roles; eso se decide desde Configuración →
Seguridad → Permisos, igual que en Finanzas.

La lista de códigos se lee del contexto al correr, no se congela aquí, para que
un código nuevo de Activos no quede fuera en silencio en bases nuevas.
Idempotente. Reversa: ``DELETE FROM rol_permisos WHERE upper(modulo)='ACTIVOS'``
y borrar la versión 415 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.415")

_ROLES = ("system_owner", "admin")
_MODULO = "ACTIVOS"


def _tabla(conn, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (nombre,)).fetchone() is not None


def run(conn) -> None:
    if not (_tabla(conn, "roles") and _tabla(conn, "rol_permisos")):
        logger.info("415: sin tablas de roles; nada que sembrar.")
        return
    from backend.application.assets.permissions import ALL_ASSET_PERMISSIONS

    acciones = sorted(code.split(".", 1)[1].lower() for code in ALL_ASSET_PERMISSIONS)
    concedidos, omitidos = 0, []
    for rol in _ROLES:
        fila = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?",
                            (rol,)).fetchone()
        if fila is None:
            omitidos.append(rol)
            continue
        rol_id = str(fila[0])
        ya = {str(r[0]).strip().lower() for r in conn.execute(
            "SELECT accion FROM rol_permisos WHERE rol_id=? AND upper(modulo)=?",
            (rol_id, _MODULO))}
        for accion in acciones:
            if accion in ya:
                continue
            conn.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
                         " VALUES (?,?,?,?,1)", (new_uuid(), rol_id, _MODULO, accion))
            concedidos += 1
    conn.commit()
    logger.info("415: %s permisos de Activos concedidos; roles omitidos: %s",
                concedidos, omitidos or "ninguno")


up = run
