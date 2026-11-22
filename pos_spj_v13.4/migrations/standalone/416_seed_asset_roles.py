"""416 — roles de Activos de §82 con sus permisos (SDLC-ASSET-006).

Decisión del responsable (2026-11-21): «Sigue el estándar de permisos, misma
lógica que Finanzas». Finanzas separa las acciones de CONTROL (autorizar,
ejecutar, contabilizar, revertir, cerrar, configurar) de las de operación para
configurar la segregación por rol (``backend/application/finance/permissions.py``)
y siembra todo en los roles de acceso total (333). Activos hace lo mismo:

* la 415 sigue sembrando todo en ``system_owner`` y ``admin``;
* esta migración crea los 11 roles de §82 como roles de DATOS (no se autoriza
  por nombre: el nombre sólo indica la función) y les siembra sus ``ACTIVOS.*``;
* cada rol lleva un solo permiso de alcance (§72/§83): ``ver.propios``,
  ``ver.sucursal`` o ``ver.empresa``; el administrador lo lleva todo;
* segregación de §84 entre roles: quien solicita una baja no la aprueba ni la
  ejecuta; quien cuenta no resuelve diferencias; quien solicita una
  transferencia no la aprueba ni la recibe; quien completa una orden no envía
  capitalizaciones; quien crea una orden no la aprueba; quien ejecuta una
  inspección no la aprueba. Ningún rol de Activos asienta ni paga (§77).

La matriz es una DEDUCCIÓN a partir de los nombres (lote 17, «decisiones a
confirmar»). Se congela aquí: cambiarla es otra migración. Un rol que ya
existe con el mismo nombre se reutiliza y sólo se le agregan los permisos que
le falten. Idempotente.

Reversa: ``DELETE FROM rol_permisos WHERE rol_id IN (SELECT id FROM roles WHERE
nombre LIKE 'asset\\_%' ESCAPE '\\')``, borrar esos roles si no tienen usuarios y
borrar la versión 416 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.application.assets.permissions import ALL_ASSET_PERMISSIONS
from backend.application.assets.permissions import AssetPermissions as P
from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.416")

_MODULO = "ACTIVOS"

_ENTRY = (P.VIEW, P.DASHBOARD_VIEW)

_READ_ALL_OPERATIONAL = (
    P.GLOBAL_SEARCH, P.CUSTODY_VIEW, P.TRANSFER_VIEW, P.MAINTENANCE_VIEW, P.WORK_ORDER_VIEW,
    P.INSPECTION_VIEW, P.PHYSICAL_INVENTORY_VIEW, P.DOCUMENT_VIEW, P.WARRANTY_VIEW,
    P.INSURANCE_VIEW, P.DISPOSAL_VIEW, P.TAG_VIEW,
)

_VIEWER = _ENTRY + (P.VIEW_BRANCH,) + _READ_ALL_OPERATIONAL

ASSET_ROLE_MATRIX: dict[str, tuple[str, ...]] = {
    # Sólo ver, en su sucursal; sin costos ni proyección financiera.
    "asset_viewer": _VIEWER,
    # Operar: alta, custodia, préstamos, solicitar y despachar transferencias,
    # reportar fallas (crear OT), documentos, etiquetas y solicitar bajas.
    "asset_operator": _VIEWER + (
        P.CREATE, P.EDIT, P.COMMISSION, P.CHANGE_CONDITION,
        P.ASSIGN, P.REASSIGN, P.RETURN, P.LOAN_CREATE, P.LOAN_RETURN, P.CUSTODY_HISTORY_VIEW,
        P.TRANSFER_REQUEST, P.TRANSFER_PREPARE, P.TRANSFER_SHIP, P.TRANSFER_CANCEL,
        P.WORK_ORDER_CREATE,
        P.DOCUMENT_UPLOAD, P.DOCUMENT_DOWNLOAD,
        P.TAG_CREATE, P.TAG_PRINT,
        P.DISPOSAL_REQUEST, P.DISPOSAL_CANCEL,
    ),
    # Custodia: sólo los activos a su cargo; devuelve lo que tiene.
    "asset_custodian": _ENTRY + (
        P.VIEW_OWN, P.CUSTODY_VIEW, P.CUSTODY_HISTORY_VIEW, P.RETURN, P.LOAN_RETURN,
        P.DOCUMENT_VIEW, P.WARRANTY_VIEW, P.TAG_VIEW,
    ),
    # Técnico: ejecuta órdenes e inspecciones (ASSIGNED llega con SDLC-ASSET-016).
    "asset_technician": _ENTRY + (
        P.VIEW_BRANCH, P.MAINTENANCE_VIEW, P.MAINTENANCE_PLAN_VIEW, P.WORK_ORDER_VIEW,
        P.WORK_ORDER_START, P.WORK_ORDER_PAUSE, P.WORK_ORDER_COMPLETE,
        P.INSPECTION_VIEW, P.INSPECTION_EXECUTE, P.CHANGE_CONDITION,
        P.DOCUMENT_VIEW, P.DOCUMENT_UPLOAD, P.TAG_VIEW,
    ),
    # Supervisor de mantenimiento: planea, aprueba, asigna y cierra (control).
    "asset_maintenance_supervisor": _ENTRY + (
        P.VIEW_BRANCH, P.MAINTENANCE_VIEW, P.MAINTENANCE_PLAN_VIEW, P.MAINTENANCE_PLAN_CREATE,
        P.MAINTENANCE_PLAN_EDIT, P.WORK_ORDER_VIEW, P.WORK_ORDER_APPROVE, P.WORK_ORDER_ASSIGN,
        P.WORK_ORDER_CLOSE, P.WORK_ORDER_CANCEL, P.MAINTENANCE_COST_VIEW, P.MAINTENANCE_COST_EDIT,
        P.INSPECTION_VIEW, P.INSPECTION_CREATE, P.INSPECTION_APPROVE, P.INSPECTION_OVERRIDE,
        P.DOCUMENT_VIEW,
    ),
    # Gerente de activos: gestiona su sucursal (control de transferencias,
    # diferencias, ejecución de bajas aprobadas, propuestas de capitalización,
    # configuración: el folio lo configura el gerente, decisión de ASSET-010).
    "asset_manager": _VIEWER + (
        P.EDIT, P.EDIT_SENSITIVE, P.SUSPEND, P.REACTIVATE, P.CUSTODY_HISTORY_VIEW,
        P.TRANSFER_APPROVE, P.TRANSFER_RECEIVE, P.TRANSFER_REJECT,
        P.COST_VIEW, P.FINANCIAL_PROJECTION_VIEW, P.CAPITALIZATION_PROPOSAL_VIEW,
        P.CAPITALIZATION_PROPOSAL_CREATE, P.CAPITALIZATION_PROPOSAL_SUBMIT,
        P.CAPITALIZATION_PROPOSAL_CANCEL,
        P.PHYSICAL_INVENTORY_CREATE, P.PHYSICAL_INVENTORY_COMPLETE, P.DISCREPANCY_VIEW,
        P.DISCREPANCY_RESOLVE,
        P.DISPOSAL_REVIEW, P.DISPOSAL_EXECUTE,
        P.WARRANTY_MANAGE, P.INSURANCE_MANAGE, P.DOCUMENT_DOWNLOAD,
        P.SETTINGS_VIEW, P.SETTINGS_MANAGE,
    ),
    # Auditor físico: cuenta; no resuelve sus propias diferencias.
    "asset_physical_auditor": _ENTRY + (
        P.VIEW_BRANCH, P.PHYSICAL_INVENTORY_VIEW, P.PHYSICAL_INVENTORY_COUNT, P.DISCREPANCY_VIEW,
        P.CUSTODY_VIEW, P.TAG_VIEW,
    ),
    # Aprobador de bajas: aprueba o rechaza; no solicita ni ejecuta.
    "asset_disposal_approver": _ENTRY + (
        P.VIEW_COMPANY, P.DISPOSAL_VIEW, P.DISPOSAL_APPROVE, P.DISPOSAL_REJECT, P.COST_VIEW,
        P.DOCUMENT_VIEW,
    ),
    # Datos maestros: catálogos, configuración, etiquetas y documentos.
    "asset_data_steward": _ENTRY + (
        P.VIEW_COMPANY, P.GLOBAL_SEARCH, P.EDIT, P.EDIT_SENSITIVE,
        P.SETTINGS_VIEW, P.SETTINGS_MANAGE,
        P.TAG_VIEW, P.TAG_CREATE, P.TAG_REPLACE,
        P.DOCUMENT_VIEW, P.DOCUMENT_UPLOAD,
    ),
    # Auditor: sólo lectura de todo, incluida la bitácora, en toda la empresa.
    "asset_auditor": tuple(sorted(
        code for code in ALL_ASSET_PERMISSIONS
        if code not in (P.VIEW_OWN, P.VIEW_BRANCH)
        and any(part in ("ver", "historial") for part in code.split(".")[1:])
    )),
    # Administrador: todo, como `admin` en la 333/415.
    "asset_administrator": tuple(sorted(ALL_ASSET_PERMISSIONS)),
}

_DESCRIPTIONS = {
    "asset_viewer": "Activos: consulta de su sucursal",
    "asset_operator": "Activos: operación (alta, custodia, transferencias, solicitudes)",
    "asset_custodian": "Activos: custodio de sus propios activos",
    "asset_technician": "Activos: técnico de mantenimiento",
    "asset_maintenance_supervisor": "Activos: supervisor de mantenimiento",
    "asset_manager": "Activos: gerente de activos de sucursal",
    "asset_physical_auditor": "Activos: conteo de inventario físico",
    "asset_disposal_approver": "Activos: aprobación de bajas",
    "asset_data_steward": "Activos: datos maestros y configuración",
    "asset_auditor": "Activos: auditoría de sólo lectura",
    "asset_administrator": "Activos: administración completa",
}


def _tabla(conn, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (nombre,)).fetchone() is not None


def run(conn) -> None:
    if not (_tabla(conn, "roles") and _tabla(conn, "rol_permisos")):
        logger.info("416: sin tablas de roles; nada que sembrar.")
        return
    roles_creados = concedidos = 0
    for rol, codigos in ASSET_ROLE_MATRIX.items():
        fila = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?", (rol,)).fetchone()
        if fila is None:
            rol_id = new_uuid()
            conn.execute("INSERT INTO roles (id, nombre, descripcion, activo) VALUES (?,?,?,1)",
                         (rol_id, rol, _DESCRIPTIONS[rol]))
            roles_creados += 1
        else:
            rol_id = str(fila[0])
        ya = {str(r[0]).strip().lower() for r in conn.execute(
            "SELECT accion FROM rol_permisos WHERE rol_id=? AND upper(modulo)=?",
            (rol_id, _MODULO))}
        for accion in sorted({code.split(".", 1)[1].lower() for code in codigos}):
            if accion in ya:
                continue
            conn.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
                         " VALUES (?,?,?,?,1)", (new_uuid(), rol_id, _MODULO, accion))
            concedidos += 1
    conn.commit()
    logger.info("416: %s roles de Activos creados, %s permisos concedidos.",
                roles_creados, concedidos)


up = run
