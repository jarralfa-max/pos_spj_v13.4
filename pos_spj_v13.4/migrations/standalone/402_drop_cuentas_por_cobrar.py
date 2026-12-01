"""402 — se retira la tabla legacy `cuentas_por_cobrar` (SDLC-CRED-001, 2026-11-16).

Desde SDLC-CRED-001 nadie la lee ni la escribe: la exposición de crédito sale
sólo de `receivables` (Finanzas). Decisión del responsable 2026-11-16: «Sí, no
contiene datos».

Seguro: si la tabla TIENE filas la migración falla con un mensaje claro y no
toca nada (no se borra deuda en silencio). Con la tabla vacía se quitan antes
las vistas que la leen (quedarían rotas) y luego la tabla; su índice
(`uq_cxc_venta_id`, 115) y sus disparadores se van con ella. El DROP corre con
`legacy_alter_table=ON` (las bases reales traen vistas rotas que el modo
moderno revalida; mismo criterio que la 292/293) y se restaura el valor previo.
Idempotente: sin la tabla no hace nada.

Reversa: volver a crear la tabla con el DDL de `m000_base_schema.py` y el
índice de la 115 (no hay datos que restaurar).
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.402")

TABLE = "cuentas_por_cobrar"


def run(conn) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (TABLE,)).fetchone() is None:
        logger.info("402: la base no tiene %s; nada que retirar.", TABLE)
        return
    rows = conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    if rows:
        raise RuntimeError(
            f"402: {TABLE} tiene {rows} fila(s); no se borra. La decisión del "
            "2026-11-16 supone la tabla vacía: revisa esos saldos (migrarlos a "
            "receivables o cerrarlos) antes de volver a arrancar.")
    views = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='view' AND sql LIKE ?",
        (f"%{TABLE}%",)).fetchall()]
    previous = conn.execute("PRAGMA legacy_alter_table").fetchone()[0]
    conn.execute("PRAGMA legacy_alter_table=ON")
    try:
        for view in views:
            conn.execute(f'DROP VIEW IF EXISTS "{view}"')
        conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
        conn.commit()
    finally:
        conn.execute(f"PRAGMA legacy_alter_table={'ON' if previous else 'OFF'}")
    logger.info("402: %s retirada (vacía); vistas que la leían: %s.", TABLE, views or "ninguna")


up = run
