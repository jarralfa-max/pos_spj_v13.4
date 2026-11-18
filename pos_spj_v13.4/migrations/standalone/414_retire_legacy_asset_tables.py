"""414 — retiro de las tablas legacy de activos (SDLC-ASSET-004).

`activos`, `mantenimientos`, `assets`, `asset_maintenance` (base m000),
`activos_depreciacion` (base m000) y `depreciacion_acumulada` (060) no tienen
lector ni escritor desde que se borró el legacy de Activos, guardan dinero en
REAL y compiten con `fixed_assets` (Finanzas) y el EAM como fuente del valor
de los activos.

Regla de esta migración:

* una tabla VACÍA se borra (con sus índices); en una base nueva eso las retira
  todas, porque m000/060 las crean vacías;
* una tabla CON FILAS se conserva intacta. Decisión del responsable
  (2026-11-02): esos datos van «al EAM nuevo cuando exista» (SDLC-ASSET-010),
  que es quien los migra; aquí sólo se avisa en el log.

Medición sobre una copia de la base real (2026-11-18): 0 filas en las seis.

Idempotente. Reversa: volver a correr `m000_base_schema._create_activos`, el
bloque `activos_depreciacion` de m000 y la 060; las tablas renacen vacías.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.414")

LEGACY_ASSET_TABLES = (
    "activos",
    "mantenimientos",
    "assets",
    "asset_maintenance",
    "activos_depreciacion",
    "depreciacion_acumulada",
)


def _exists(conn, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def run(conn) -> None:
    for table in LEGACY_ASSET_TABLES:
        if not _exists(conn, table):
            continue
        # Nombre de tabla de una tupla fija, no de un dato externo.
        rows = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        if rows:
            logger.warning(
                "Tabla legacy %s conservada con %d filas: se migra al EAM (SDLC-ASSET-010).",
                table, rows)
            continue
        conn.execute(f'DROP TABLE "{table}"')  # sus índices se van con ella
    conn.commit()


up = run
