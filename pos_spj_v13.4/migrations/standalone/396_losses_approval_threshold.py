"""SDLC-LOSS-001 — umbral de aprobación de mermas en el catálogo gobernado.

Registra ``losses.approval.manager_threshold_pct`` (5 %, decisión 2026-11-02)
llamando a ``sync_configuration_catalog``, que es idempotente. Sin tablas nuevas.
"""

from __future__ import annotations

import logging

from backend.application.settings.catalog import sync_configuration_catalog

logger = logging.getLogger("spj.migrations.396")


def run(conn) -> None:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='configuration_definitions'"
    ).fetchone()
    if exists is None:
        logger.info("396: sin tablas de configuración; nada que sincronizar.")
        return
    count = sync_configuration_catalog(conn)
    conn.commit()
    logger.info("396: %d definiciones de configuración sincronizadas.", count)


up = run
