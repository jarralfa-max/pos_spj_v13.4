"""450 — persistencia base del EAM de Activos (SDLC-ASSET-010).

Crea, born-clean (UUIDv7 TEXT, sin REAL), las tablas del registro de activos:
``asset_categories`` (con el seed configurable de §15), ``asset_locations``
(jerarquía Empresa → Sucursal → Área → Cuarto → Posición), ``asset_registry``
(el activo; ``assets`` es nombre legacy retirado por la 414), ``asset_tags``
(etiqueta/QR) y ``asset_number_settings`` (formato del folio por sucursal;
decisión 2026-11-02: lo configura el gerente). El consecutivo del folio usa el
contador seguro de documentos (``document_number_sequences``, migración 216).

Sólo agrega. Idempotente (``IF NOT EXISTS`` / ``INSERT OR IGNORE`` por código).
Reversa: borrar las cinco tablas y la versión 450 de ``schema_migrations``.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from backend.infrastructure.db.schema.assets_schema import (
    create_assets_schema,
    seed_asset_categories,
)

logger = logging.getLogger("spj.migrations.450")


def run(conn) -> None:
    create_assets_schema(conn)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    added = seed_asset_categories(conn, now=now)
    conn.commit()
    logger.info("450: esquema del EAM de Activos creado; %d categorías sembradas.", added)


up = run
