"""400 — operaciones de Ventas ya aplicadas (SDLC-ARQ-IDEM-002, 2026-11-16).

Reintentar un cobro, una devolución o un reverso que sí se aplicó (timeout,
reinicio) fallaba con "transición inválida" y el cajero repetía la venta; una
devolución repetida con cantidad pendiente se registraba dos veces.

Crea `sales_processed_operations` (`operation_id` único, tipo, venta, datos de
la solicitud y resultado), mismo patrón que `cash_processed_operations` (175).
Vía el esquema canónico de Ventas (patrón 288/341/356). Sólo agrega; no toca
ninguna venta. Idempotente.

Reversa: quitar la tabla `sales_processed_operations` junto con revertir el
código del ítem.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.400")


def run(conn) -> None:
    from backend.infrastructure.db.schema.sales_schema import create_sales_schema

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sales'"
                    ).fetchone() is None:
        logger.info("400: base sin Ventas canónicas; nada que agregar.")
        return
    create_sales_schema(conn)
    conn.commit()
    logger.info("400: registro de operaciones de Ventas ya aplicadas.")


up = run
