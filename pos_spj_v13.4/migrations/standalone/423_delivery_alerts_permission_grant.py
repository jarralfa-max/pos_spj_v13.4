"""423 — `DELIVERY.alertas.ver` otorgado a quien recibe las alertas de Pedidos (SDLC-ORD-011).

Decisión del responsable (2026-11-21): la alerta de entrega fallida la recibe
quien tenga `DELIVERY.alertas.ver` en la sucursal del pedido. Antes iba por el
texto de rol (`admin`, `gerente`). El código ya era otorgable (catálogo
derivado de `backend/application/orders_delivery/permissions.py`), pero ningún
rol lo tenía: otorgable ≠ otorgado. Sin esta migración, al cambiar a permiso el
gerente dejaría de recibir la alerta.

Se concede a los mismos roles que la recibían: `gerente`, más `admin` y
`system_owner` por el estándar (ambos ya tienen acceso total; la fila deja
explícito el otorgamiento en la matriz). Sólo agrega, idempotente.
"""

from __future__ import annotations

import logging

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.423")

_ROLES = ("system_owner", "admin", "gerente")
_MODULO, _ACCION = "DELIVERY", "alertas.ver"


def run(conn) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rol_permisos'"
                    ).fetchone() is None:
        return
    concedidos = 0
    for rol in _ROLES:
        fila = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?", (rol,)).fetchone()
        if fila is None:
            continue
        ya = conn.execute(
            "SELECT 1 FROM rol_permisos WHERE rol_id=? AND upper(modulo)=? AND lower(accion)=?",
            (str(fila[0]), _MODULO, _ACCION)).fetchone()
        if ya:
            continue
        conn.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
                     " VALUES (?,?,?,?,1)", (new_uuid(), str(fila[0]), _MODULO, _ACCION))
        concedidos += 1
    conn.commit()
    logger.info("423: DELIVERY.alertas.ver concedido a %s rol(es).", concedidos)


up = run
