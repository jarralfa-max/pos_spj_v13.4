"""498 — planes y órdenes de trabajo de mantenimiento (SDLC-ASSET-016).

Crea, born-clean, ``maintenance_plans``, ``maintenance_work_orders`` (folio por
sucursal, costos como texto Decimal) y su ejecución: tareas, tramos de trabajo
y recursos (§22-§28). Una sola OT por plan y vencimiento (índice único parcial,
base de la generación automática de SDLC-ASSET-017). Sólo agrega; idempotente.
Reversa: borrar las cinco tablas y la versión 498 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.assets_schema import create_assets_maintenance_schema

logger = logging.getLogger("spj.migrations.498")


def run(conn) -> None:
    create_assets_maintenance_schema(conn)
    conn.commit()
    logger.info("498: mantenimiento de Activos creado.")


up = run
