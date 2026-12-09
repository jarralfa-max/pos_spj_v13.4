"""500 — la OT guarda el estado del activo antes de mantenimiento (decisión 2026-12-08).

Al INICIAR una orden de trabajo el activo pasa a ``IN_MAINTENANCE``; al completarla
o cancelarla regresa al estado que tenía antes de la primera OT abierta. Ese estado
se guarda en ``maintenance_work_orders.asset_status_before_maintenance`` (TEXT con
CHECK sobre ``AssetStatus``, NULL en las órdenes que nunca se iniciaron).

Sólo agrega; idempotente (revisa las columnas antes del ALTER). No rellena filas
previas: las OT ya iniciadas antes de esta versión no retuvieron al activo.
Reversa: reconstruir ``maintenance_work_orders`` sin la columna y quitar la
versión 500 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.assets_schema import (
    MAINTENANCE_WORK_ORDER_HOLD_COLUMNS,
)

logger = logging.getLogger("spj.migrations.500")


def run(conn) -> None:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(maintenance_work_orders)")}
    for column, ddl in MAINTENANCE_WORK_ORDER_HOLD_COLUMNS:
        if column not in existing:
            conn.execute(f"ALTER TABLE maintenance_work_orders ADD COLUMN {column} {ddl}")
    conn.commit()
    logger.info("500: maintenance_work_orders guarda el estado del activo antes de la OT.")


up = run
