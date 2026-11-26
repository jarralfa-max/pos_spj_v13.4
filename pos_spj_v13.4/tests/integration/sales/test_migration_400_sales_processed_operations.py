"""SDLC-ARQ-IDEM-002 — migración 400: registro de operaciones de Ventas aplicadas.

Siempre sobre bases SQLite en el directorio temporal de pytest, nunca sobre un
`.db` real. La base "anterior" tiene Ventas canónicas sin la tabla nueva.
"""
from __future__ import annotations

import importlib
import sqlite3

from backend.infrastructure.db.schema import sales_schema
from backend.shared.ids import new_uuid

m400 = importlib.import_module("migrations.standalone.400_sales_processed_operations")


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_creates_the_table_without_touching_sales(tmp_path):
    conn = sqlite3.connect(tmp_path / "pre_400.sqlite")
    conn.execute(sales_schema._DDL[0])
    sale_id = new_uuid()
    conn.execute("INSERT INTO sales (id, branch_id, cashier_user_id, operation_id, created_at)"
                 " VALUES (?,?,?,?,'2026-11-01')",
                 (sale_id, new_uuid(), new_uuid(), new_uuid()))
    conn.commit()

    m400.run(conn)
    m400.run(conn)                                    # idempotente

    assert "sales_processed_operations" in _tables(conn)
    assert conn.execute("SELECT id FROM sales").fetchall() == [(sale_id,)]
    op = new_uuid()
    conn.execute("INSERT INTO sales_processed_operations (id, operation_id, operation_type,"
                 " sale_id, request_json, result_json, processed_at)"
                 " VALUES (?,?,?,?,'{}','{}','2026-11-16')", (new_uuid(), op, "CHECKOUT", sale_id))
    try:
        conn.execute("INSERT INTO sales_processed_operations (id, operation_id, operation_type,"
                     " sale_id, request_json, result_json, processed_at)"
                     " VALUES (?,?,?,?,'{}','{}','2026-11-16')",
                     (new_uuid(), op, "CHECKOUT", sale_id))
        raise AssertionError("operation_id debía ser único")
    except sqlite3.IntegrityError:
        pass
    conn.close()


def test_without_canonical_sales_it_does_nothing(tmp_path):
    conn = sqlite3.connect(tmp_path / "sin_ventas.sqlite")
    m400.run(conn)
    assert "sales_processed_operations" not in _tables(conn)
    conn.close()
