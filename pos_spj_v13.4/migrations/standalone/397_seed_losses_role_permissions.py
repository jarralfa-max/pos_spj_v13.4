"""397 — siembra los permisos de Mermas (`MERMA.<accion>`) en `rol_permisos`
(SDLC-LOSS-001, decisión del responsable 2026-11-20: «siembra los permisos de
merma a los roles»).

La aprobación de mermas exige `MERMA.aprobar` y, por encima del umbral (5 % del
stock), `MERMA.aprobar_sobre_limite` («requiere gerente», decisión 2026-11-02).
Eran OTORGABLES (migración 347) pero nadie los tenía: sólo `admin`, por el
comodín de nombre de rol, podía aprobar.

- `system_owner` y `admin`: todo el vocabulario (`system_owner` no recibe el
  comodín; `admin` se siembra igual para que la matriz lo muestre).
- `gerente`: reportar, revisar, aprobar, aprobar sobre límite, rechazar, aplicar
  a inventario y valorizar (aprobar descarga y valúa en la misma transacción),
  y sus páginas de consulta.
- `cajero` y `almacen` (quien registra la merma): sólo reportar y enviar.
- El resto de los roles no recibe nada. No hay rol «supervisor» sembrado.

Un rol que no exista se OMITE, nunca se crea. Las acciones se transcriben (foto
fija); la prueba las compara con `ALL_LOSS_PERMISSIONS`.
"""

from __future__ import annotations

import logging

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.397")

MODULO = "MERMA"

_TODAS = (
    "acceso",
    "accion_correctiva.crear",
    "accion_correctiva.ver",
    "accion_correctiva.verificar",
    "alertas.ver",
    "analisis.ver",
    "aprobar",
    "aprobar_sobre_limite",
    "auditoria.ver",
    "borrador.editar",
    "caducidad_dano.ver",
    "calidad.condenar",
    "calidad.rechazar",
    "calidad.ver",
    "causa_raiz.gestionar",
    "cerrar",
    "clasificaciones.gestionar",
    "configuracion.ver",
    "costo.ver",
    "disposicion.autorizar",
    "disposicion.completar",
    "disposicion.planear",
    "disposicion.ver",
    "enviar",
    "exportar",
    "inventario.aplicar",
    "inventario.reversar",
    "inventario.ver",
    "investigacion.abrir",
    "investigacion.concluir",
    "investigacion.investigar",
    "investigacion.ver",
    "motivos.gestionar",
    "notificaciones.gestionar",
    "pendientes.ver",
    "politicas.gestionar",
    "produccion.ver",
    "reabrir",
    "rechazar",
    "reclamaciones.gestionar",
    "recuperacion.aprobar",
    "recuperacion.registrar",
    "recuperacion.ver",
    "registro.ver",
    "rendimiento.ver",
    "reportar",
    "resumen.ver",
    "revisar",
    "transferencia.vincular",
    "valorizar",
    "ver",
    "ver.sucursal_propia",
    "ver.sucursales_asignadas",
    "ver.todas_sucursales",
)

_GERENTE = (
    "acceso", "ver", "ver.sucursal_propia", "costo.ver", "resumen.ver", "registro.ver",
    "pendientes.ver", "produccion.ver", "inventario.ver", "caducidad_dano.ver",
    "calidad.ver", "rendimiento.ver", "recuperacion.ver", "disposicion.ver",
    "investigacion.ver", "accion_correctiva.ver", "alertas.ver", "analisis.ver",
    "reportar", "borrador.editar", "enviar", "revisar", "aprobar",
    "aprobar_sobre_limite", "rechazar", "inventario.aplicar", "valorizar",
)

#: Quien registra la merma: la reporta y la envía; nunca la aprueba.
_REPORTA = ("registro.ver", "reportar", "enviar")

_ASIGNACIONES: dict[str, tuple[str, ...]] = {
    "system_owner": _TODAS,
    "admin": _TODAS,
    "gerente": _GERENTE,
    "cajero": _REPORTA,
    "almacen": _REPORTA,
}


def _tabla_existe(conn, nombre: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nombre,)
    ).fetchone() is not None


def _rol_id(conn, nombre: str) -> str | None:
    fila = conn.execute(
        "SELECT id FROM roles WHERE lower(trim(nombre))=?", (nombre.strip().lower(),)
    ).fetchone()
    return None if fila is None else str(fila[0])


def run(conn) -> None:
    if not (_tabla_existe(conn, "roles") and _tabla_existe(conn, "rol_permisos")):
        logger.info("397: sin tablas de roles/permisos; nada que sembrar.")
        return
    concedidos, omitidos = 0, []
    for rol, acciones in _ASIGNACIONES.items():
        rol_id = _rol_id(conn, rol)
        if rol_id is None:
            omitidos.append(rol)
            continue
        for accion in acciones:
            cur = conn.execute(
                "INSERT OR IGNORE INTO rol_permisos (id, rol_id, modulo, accion, permitido) "
                "VALUES (?,?,?,?,1)", (new_uuid(), rol_id, MODULO, accion))
            concedidos += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    conn.commit()
    logger.info("397: %s permisos MERMA concedidos; roles ausentes omitidos: %s",
                concedidos, omitidos or "ninguno")


up = run
