"""414 — retiro de las tablas legacy de activos (SDLC-ASSET-004).

`activos`, `mantenimientos`, `assets`, `asset_maintenance`,
`activos_depreciacion` y `depreciacion_acumulada` no tienen lector ni escritor
desde que se borró el legacy de Activos, guardan dinero en REAL y compiten con
`fixed_assets` (Finanzas) y el EAM como fuente del valor de los activos.

Decisión del responsable (2026-11-20): «Sí, elimina todo lo que sea legacy».
m000 ya no las crea y la 060 se borró; esta migración las retira de las bases
existentes. Fase de desarrollo, sin datos: si alguna tuviera filas, la
migración FALLA con la lista de tablas y filas, y no borra ninguna. Nunca se
conserva una en silencio ni se tiran datos sin que alguien lo vea.

Medición sobre una copia de la base real (2026-11-18): 0 filas en las seis.

Idempotente. Reversa: no hay; las tablas no tenían lector, escritor ni datos.
"""

from __future__ import annotations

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
    present = [table for table in LEGACY_ASSET_TABLES if _exists(conn, table)]
    # Nombres de tabla de una tupla fija, no de un dato externo.
    counts = {table: conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
              for table in present}
    with_rows = {table: rows for table, rows in counts.items() if rows}
    if with_rows:
        detail = ", ".join(f"{table} ({rows} filas)" for table, rows in with_rows.items())
        raise RuntimeError(
            "414: tablas legacy de activos con datos; no se borra ninguna: "
            f"{detail}. Respáldalas o mígralas antes de actualizar (SDLC-ASSET-004).")
    for table in present:
        conn.execute(f'DROP TABLE "{table}"')  # sus índices se van con ella
    conn.commit()


up = run
