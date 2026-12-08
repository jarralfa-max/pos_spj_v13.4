"""527 — `sales.status` sólo admite estados de `SaleStatus` (SDLC-ARQ-IDEM-005).

`sales.status` no tenía CHECK: un estado mal escrito se guardaba y ningún
mapa de estados podía traducirlo. Una tabla existente no admite agregar un
CHECK sin reconstruirla, así que se crean dos triggers (INSERT y UPDATE OF
status) que rechazan un estado inexistente. Vía el esquema canónico de Ventas
(patrón 356). No cambia ni borra filas: las que ya tuvieran un estado inválido
se cuentan en el log para corregirlas a mano. Idempotente.

Reversa: quitar los triggers `trg_sales_status_check_insert` y
`trg_sales_status_check_update`.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.527")


def run(conn) -> None:
    from backend.infrastructure.db.schema.sales_schema import (
        create_sales_schema,
        invalid_sale_status_count,
    )

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sales'"
                    ).fetchone() is None:
        logger.info("527: base sin Ventas canónicas; nada que agregar.")
        return
    invalidas = invalid_sale_status_count(conn)
    if invalidas:
        logger.warning("527: %d venta(s) con estado inexistente; no se modifican.", invalidas)
    create_sales_schema(conn)
    conn.commit()
    logger.info("527: CHECK de sales.status por trigger.")


up = run
