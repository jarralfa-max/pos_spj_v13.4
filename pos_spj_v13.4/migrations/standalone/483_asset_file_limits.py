"""483 — límites de archivos de activos configurables por empresa (SDLC-ASSET-009).

Decisión del responsable (2026-12-01): fotos JPG/PNG/WEBP/HEIC hasta 10 MB y
documentos PDF/JPG/PNG/DOCX/XLSX hasta 25 MB, configurables por empresa. Sincroniza
el catálogo gobernado para que existan las definiciones `assets.files.*` (ámbitos
GLOBAL y COMPANY). Sin esquema nuevo. Idempotente; sin las tablas de configuración
no hace nada (rige la omisión del catálogo).
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.483")


def run(conn) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'"
                    " AND name='configuration_definitions'").fetchone() is None:
        logger.info("483: sin tablas de configuración; rige la omisión del catálogo.")
        return
    from backend.application.settings.catalog import sync_configuration_catalog

    count = sync_configuration_catalog(conn)
    conn.commit()
    logger.info("483: %d definiciones de configuración sincronizadas.", count)


up = run
