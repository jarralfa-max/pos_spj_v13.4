"""420 — el esquema de RRHH y Proveedores sólo lo crean migraciones (SDLC-CORE-003).

Hasta ahora `build_hr_presenter` y `build_supplier_presenter` (UI) ejecutaban
`create_hr_schema`/`create_supplier_schema` cada vez que se abría la vista. Esa
llamada desaparece de la UI; esta migración ejecuta una vez más los mismos
creadores idempotentes para que una base existente termine con exactamente el
esquema que antes completaba la vista (tablas `IF NOT EXISTS` y columnas de
`upgrade_hr_schema`), igual que una base nueva.

Sólo agrega. Idempotente. Reversa: borrar la versión 420 de `schema_migrations`
(no hay nada que deshacer: no crea nada que la vista no creara antes).
"""

from __future__ import annotations

import logging

from backend.infrastructure.db.schema.hr_schema import create_hr_schema
from backend.infrastructure.db.schema.supplier_schema import create_supplier_schema

logger = logging.getLogger("spj.migrations.420")


def run(conn) -> None:
    create_hr_schema(conn)
    create_supplier_schema(conn)
    conn.commit()
    logger.info("420: esquema de RRHH y Proveedores asegurado desde migraciones.")


up = run
