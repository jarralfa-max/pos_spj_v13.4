"""356 — un intento de pago, un pago (SDLC-ARQ-IDEM-001, 2026-11-04).

El POS generaba un `operation_id` nuevo por clic y `sale_payments` no lo
guardaba: un doble clic o un reintento tras lentitud registraba el pago dos
veces, y el cobro lo llevaba dos veces a Caja y a Finanzas.

Agrega `operation_id` a `sale_payments` y a `sale_payment_voids` (el del pago
anulado) e índices únicos PARCIALES (`WHERE operation_id IS NOT NULL`): los
pagos anteriores a esta migración quedan con NULL y siguen siendo válidos.
Todo vía el esquema canónico de Ventas (patrón 288/341). Idempotente.

Reversa: quitar los índices ux_sale_payments_operation_id y
ux_sale_payment_voids_operation_id y la columna operation_id de ambas tablas
(SQLite >= 3.35), junto con revertir el código del ítem.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.356")


def run(conn) -> None:
    from backend.infrastructure.db.schema.sales_schema import create_sales_schema

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sales'"
                    ).fetchone() is None:
        logger.info("356: base sin Ventas canónicas; nada que agregar.")
        return
    create_sales_schema(conn)
    conn.commit()
    logger.info("356: operation_id único en pagos de venta.")


up = run
