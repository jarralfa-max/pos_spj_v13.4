"""526 — intentos y último error del outbox de ventas (SDLC-SALES-003).

`sales_outbox` no tenía contador de intentos ni error registrado (Caja y
Finanzas sí): un `SALE_COMPLETED` que siempre fallaba se reintentaba en cada
operación del POS y sólo quedaba en el log, y la venta nunca llegaba al mayor.

Agrega `attempt_count` (INTEGER NOT NULL DEFAULT 0) y `last_error` (TEXT) vía
el esquema canónico de Ventas (patrón 356). Las filas existentes quedan con 0
intentos y sin error; ninguna cambia de estado. Idempotente.

Reversa: quitar las dos columnas de `sales_outbox` (SQLite >= 3.35) junto con
revertir el código del ítem; un evento en DEAD_LETTER vuelve a PENDING con
`UPDATE sales_outbox SET status='PENDING' WHERE status='DEAD_LETTER'`.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.526")


def run(conn) -> None:
    from backend.infrastructure.db.schema.sales_schema import create_sales_schema

    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sales'"
                    ).fetchone() is None:
        logger.info("526: base sin Ventas canónicas; nada que agregar.")
        return
    create_sales_schema(conn)
    conn.commit()
    logger.info("526: sales_outbox con intentos y último error.")


up = run
