"""496 — custodia y préstamos de activos (SDLC-ASSET-014).

Crea, born-clean, ``asset_assignments`` (historial de custodia, §19) y
``asset_loans`` (préstamos temporales, §21). Una sola custodia activa y un solo
préstamo activo por activo: índices únicos parciales ``WHERE returned_at IS NULL``.
Sólo agrega; idempotente. Reversa: borrar las dos tablas y la versión 496.
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.assets_schema import create_assets_custody_schema

logger = logging.getLogger("spj.migrations.496")


def run(conn) -> None:
    create_assets_custody_schema(conn)
    conn.commit()
    logger.info("496: custodia y préstamos de Activos creados.")


up = run
