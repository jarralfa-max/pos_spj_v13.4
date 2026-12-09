"""499 — medidores de activos y disparo de mantenimiento por umbral (SDLC-ASSET-017).

Crea, born-clean, ``asset_meters`` (lectura acumulada en texto Decimal) y
``asset_meter_readings`` (historial, idempotente por ``operation_id``), y agrega a
``maintenance_plans`` el disparo estructurado por medidor (``meter_id``,
``meter_interval``, ``meter_next_due``) que sustituye al texto libre de
``meter_trigger``. Sólo agrega; idempotente (revisa las columnas antes del ALTER).
Reversa: borrar las dos tablas, las tres columnas (copia de tabla) y la versión
499 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.assets_schema import (
    MAINTENANCE_PLAN_METER_COLUMNS,
    create_assets_meter_schema,
)

logger = logging.getLogger("spj.migrations.499")


def run(conn) -> None:
    create_assets_meter_schema(conn)
    existing = {row[1] for row in conn.execute("PRAGMA table_info(maintenance_plans)")}
    for column, ddl in MAINTENANCE_PLAN_METER_COLUMNS:
        if column not in existing:
            conn.execute(f"ALTER TABLE maintenance_plans ADD COLUMN {column} {ddl}")
    conn.commit()
    logger.info("499: medidores de Activos y disparo por umbral creados.")


up = run
