"""495 — auditoría, outbox e idempotencia de Activos (SDLC-ASSET-011).

Crea, born-clean, ``asset_audit_log`` (campos de §86), ``asset_outbox`` (con
reintentos y DEAD_LETTER), ``asset_processed_operations`` (una operación se
aplica una sola vez, §88) y ``asset_processed_events`` (eventos ajenos ya
consumidos). Sólo agrega; idempotente (``IF NOT EXISTS``).
Reversa: borrar las cuatro tablas y la versión 495 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.assets_schema import create_assets_operations_schema

logger = logging.getLogger("spj.migrations.495")


def run(conn) -> None:
    create_assets_operations_schema(conn)
    conn.commit()
    logger.info("495: auditoría, outbox e idempotencia de Activos creadas.")


up = run
