"""525 — product_price_revision: cambiar UN precio de una lista aprobada
(SDLC-PRICE-001).

Una lista aprobada o activa no admite cambios en sus filas y el esquema sólo
permite una fila por lista/producto/sucursal (`UNIQUE` de `product_price`), así
que corregir un precio obligaba a duplicar la lista completa. La tabla nueva
guarda revisiones de una línea con vigencia, motivo, autor, aprobador y mínimo;
la fila original queda como histórico.

Re-ejecuta el idempotente ``create_pricing_schema`` (mismo patrón que 259): el
DDL vive sólo en ``pricing_schema.py``. Sólo agrega una tabla y un índice;
ninguna fila existente cambia.

Reversa: eliminar la tabla `product_price_revision` (el precio vuelve a ser el
de la línea, como antes).
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.pricing_schema import create_pricing_schema

logger = logging.getLogger("spj.migrations.525")


def run(conn) -> None:
    create_pricing_schema(conn)
    conn.commit()
    logger.info("525: product_price_revision asegurada.")


up = run
