"""422 — PIN de entrega, ubicación del repartidor y configuración de Pedidos (SDLC-ORD-007).

Dos patas, como la 267: el esquema canónico (`orders_delivery_schema.py`) ya
trae la columna y las tablas para una base nueva; aquí se agrega la columna
`delivery_jobs.delivery_pin_hash` a las bases existentes (SQLite no la crea con
`CREATE TABLE IF NOT EXISTS`) y se vuelve a correr el esquema, que crea
`delivery_driver_locations`, `orders_delivery_settings` y sus índices.

Idempotente. No siembra configuración: sin fila, el umbral del PIN es el de
fábrica (`DEFAULT_PIN_THRESHOLD`, 500).
"""

from __future__ import annotations

from backend.infrastructure.db.schema.orders_delivery_schema import create_orders_delivery_schema


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def run(conn) -> None:
    existentes = _columns(conn, "delivery_jobs")
    if existentes and "delivery_pin_hash" not in existentes:
        conn.execute("ALTER TABLE delivery_jobs ADD COLUMN delivery_pin_hash TEXT")
    create_orders_delivery_schema(conn)
    conn.commit()


up = run
