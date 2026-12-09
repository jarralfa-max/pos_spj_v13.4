"""Migración 526 (SDLC-SALES-003): intentos y último error en `sales_outbox`.

Dos bases temporales (nunca un `.db` real):

* una nueva con el motor oficial completo: la 526 queda registrada y las
  columnas existen;
* una con la forma ANTERIOR de `sales_outbox` (sin las columnas) y un evento
  pendiente, que recibe la 526: las columnas aparecen, el evento conserva su
  estado con 0 intentos y re-ejecutarla no cambia nada.

(No se reproduce la base anterior quitando columnas de una base migrada:
`ALTER TABLE … DROP COLUMN` revalida todo el esquema y una vista legacy de la
cadena de migraciones, `v_negative_inventory`, apunta a una tabla retirada.)
"""

from __future__ import annotations

import importlib
import sqlite3

engine = importlib.import_module("migrations.engine")
m526 = importlib.import_module("migrations.standalone.526_sales_outbox_attempts")


def _columnas(conn) -> list[str]:
    return [r[1] for r in conn.execute("PRAGMA table_info(sales_outbox)")]


def test_base_nueva_registra_la_526_con_las_columnas(tmp_path):
    nueva = sqlite3.connect(tmp_path / "nueva.sqlite")
    engine.up(nueva)
    assert {"attempt_count", "last_error"} <= set(_columnas(nueva))
    assert nueva.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='526'"
                         ).fetchone()[0] == 1
    nueva.close()


def test_base_anterior_recibe_las_columnas_sin_tocar_eventos(tmp_path):
    vieja = sqlite3.connect(tmp_path / "anterior.sqlite")
    # Esquema de Ventas con `sales_outbox` en su forma de antes del ítem
    # (sales_schema.py en e70ae22a).
    from backend.infrastructure.db.schema.sales_schema import create_sales_schema
    create_sales_schema(vieja)
    vieja.execute("DROP TABLE sales_outbox")
    vieja.execute("""CREATE TABLE sales_outbox (
        id TEXT NOT NULL PRIMARY KEY, event_id TEXT NOT NULL UNIQUE,
        event_name TEXT NOT NULL, payload_json TEXT NOT NULL,
        operation_id TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
        created_at TEXT NOT NULL, dispatched_at TEXT)""")
    vieja.execute("INSERT INTO sales_outbox (id, event_id, event_name, payload_json,"
                  " operation_id, status, created_at) VALUES"
                  " ('01900000-0000-7000-8000-0000000000b1','01900000-0000-7000-8000-0000000000b2',"
                  " 'SALE_COMPLETED','{}','01900000-0000-7000-8000-0000000000b3','PENDING','x')")
    vieja.commit()
    m526.run(vieja)
    assert {"attempt_count", "last_error"} <= set(_columnas(vieja))
    assert vieja.execute("SELECT status, attempt_count, last_error FROM sales_outbox"
                         ).fetchone() == ("PENDING", 0, None)
    m526.run(vieja)
    assert _columnas(vieja).count("attempt_count") == 1
    assert vieja.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    vieja.close()
