# migrations/standalone/507_logistics_172_173_reapply.py (SDLC-CORE-004, verificación 2026-12-08)
"""Vuelve a asegurar las tablas de las migraciones 172/173 de Logística.

Las versiones "172" y "173" las ocuparon dos pares de migraciones: Logística
(`6aa8a7d1`, 2026-08-01) e Inventario (`dbc21658`/`2c95d631`, 2026-08-02, hoy 505/506).
Una base migrada con el código de la línea de Inventario antes del merge
`35f03a11` quedó con "172"/"173" marcadas por Inventario, así que el motor
nunca le corre las de Logística y le faltan `logistics_loading_authorizations` y
`logistics_shipment_photos` (verificado sobre una base temporal migrada con
`f877b145`). Esta migración repite su DDL tal cual, con `IF NOT EXISTS`: en toda
base que siguió la historia normal no cambia nada.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.507")

_TABLES = {
    # Igual que 172_logistics_loading_authorizations.py
    "logistics_loading_authorizations": """CREATE TABLE IF NOT EXISTS logistics_loading_authorizations (
            id TEXT NOT NULL PRIMARY KEY,
            shipment_id TEXT NOT NULL REFERENCES logistics_shipments(id),
            source_line_id TEXT NOT NULL,
            authorized_by_user_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            operation_id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            UNIQUE(shipment_id, source_line_id)
        )""",
    # Igual que 173_logistics_shipment_photos.py
    "logistics_shipment_photos": """CREATE TABLE IF NOT EXISTS logistics_shipment_photos (
            id TEXT NOT NULL PRIMARY KEY,
            shipment_id TEXT NOT NULL REFERENCES logistics_shipments(id),
            assignment_id TEXT NOT NULL REFERENCES logistics_shipment_contents(id),
            file_name TEXT NOT NULL,
            content_type TEXT NOT NULL,
            actor_user_id TEXT NOT NULL,
            operation_id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        )""",
}


def _table_exists(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)).fetchone() is not None


def run(conn) -> None:
    for name, ddl in _TABLES.items():
        if _table_exists(conn, name):
            continue
        conn.execute(ddl)
        logger.info("507: %s creada (172/173 de Logística sombreadas por Inventario)", name)
    conn.commit()


up = run
