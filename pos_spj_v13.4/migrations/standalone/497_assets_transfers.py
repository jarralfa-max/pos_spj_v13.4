"""497 — transferencias de activos entre sucursales (SDLC-ASSET-015).

Crea, born-clean, ``asset_transfers`` (solicitar → aprobar → preparar → enviar →
recibir, con rechazo y cancelación, §20). Una sola transferencia abierta por
activo (índice único parcial, §88). Sólo agrega; idempotente.
Reversa: borrar la tabla y la versión 497 de ``schema_migrations``.
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.assets_schema import create_assets_transfer_schema

logger = logging.getLogger("spj.migrations.497")


def run(conn) -> None:
    create_assets_transfer_schema(conn)
    conn.commit()
    logger.info("497: transferencias de Activos creadas.")


up = run
