"""SDLC-ARQ-IDEM-001 — migración 356: `operation_id` único en pagos de venta.

Siempre sobre bases SQLite creadas en el directorio temporal de pytest, nunca
sobre un `.db` real. La base "anterior" usa el DDL de `sale_payments` y
`sale_payment_voids` tal como estaba en 1c4786a7 (sin la columna).
"""
from __future__ import annotations

import importlib
import sqlite3

import pytest

from backend.infrastructure.db.schema import sales_schema
from backend.shared.ids import new_uuid

m356 = importlib.import_module("migrations.standalone.356_sale_payment_operation_id")

_OLD_PAYMENTS = """
    CREATE TABLE sale_payments (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        method TEXT NOT NULL,
        amount TEXT NOT NULL,
        reference TEXT,
        captured_by_user_id TEXT NOT NULL,
        captured_at TEXT NOT NULL
    )"""
_OLD_VOIDS = """
    CREATE TABLE sale_payment_voids (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        payment_id TEXT NOT NULL UNIQUE,
        method TEXT NOT NULL,
        amount TEXT NOT NULL,
        reference TEXT,
        captured_by_user_id TEXT NOT NULL,
        captured_at TEXT NOT NULL,
        reason TEXT NOT NULL,
        voided_by_user_id TEXT NOT NULL,
        voided_at TEXT NOT NULL
    )"""


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _indexes(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}


@pytest.fixture
def old_db(tmp_path):
    conn = sqlite3.connect(tmp_path / "pre_356.sqlite")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(sales_schema._DDL[0])            # `sales`, sin cambios en este ítem
    conn.execute(_OLD_PAYMENTS)
    conn.execute(_OLD_VOIDS)
    sale_id = new_uuid()
    conn.execute(
        "INSERT INTO sales (id, branch_id, cashier_user_id, operation_id, status, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (sale_id, new_uuid(), new_uuid(), new_uuid(), "COMPLETED", "2026-11-01"))
    for amount in ("60.00", "40.00"):
        conn.execute("INSERT INTO sale_payments VALUES (?,?,?,?,?,?,?)",
                     (new_uuid(), sale_id, "CASH", amount, None, new_uuid(), "2026-11-01"))
    conn.commit()
    yield conn, sale_id
    conn.close()


def test_356_adds_columns_and_indexes_and_keeps_existing_payments(old_db):
    conn, sale_id = old_db

    m356.run(conn)
    m356.run(conn)                                  # idempotente

    assert "operation_id" in _columns(conn, "sale_payments")
    assert "operation_id" in _columns(conn, "sale_payment_voids")
    assert {"ux_sale_payments_operation_id",
            "ux_sale_payment_voids_operation_id"} <= _indexes(conn)
    rows = conn.execute("SELECT amount, operation_id FROM sale_payments WHERE sale_id=?"
                        " ORDER BY amount", (sale_id,)).fetchall()
    assert rows == [("40.00", None), ("60.00", None)]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_356_on_a_database_without_canonical_sales_does_nothing(tmp_path):
    conn = sqlite3.connect(tmp_path / "sin_ventas.sqlite")
    m356.run(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='sale_payments'"
                        ).fetchone() is None
    conn.close()


def test_the_database_rejects_two_payments_with_the_same_operation_id(old_db):
    conn, sale_id = old_db
    m356.run(conn)
    insert = ("INSERT INTO sale_payments (id, sale_id, method, amount, reference,"
              " captured_by_user_id, captured_at, operation_id) VALUES (?,?,?,?,?,?,?,?)")
    op = new_uuid()
    conn.execute(insert, (new_uuid(), sale_id, "CARD", "10", None, new_uuid(), "t", op))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, (new_uuid(), sale_id, "CARD", "10", None, new_uuid(), "t", op))
    # Los históricos sin clave (NULL) siguen admitiéndose de a varios.
    conn.execute(insert, (new_uuid(), sale_id, "CASH", "1", None, new_uuid(), "t", None))
    conn.execute(insert, (new_uuid(), sale_id, "CASH", "1", None, new_uuid(), "t", None))


def test_the_database_rejects_two_voids_with_the_same_operation_id(old_db):
    conn, sale_id = old_db
    m356.run(conn)
    insert = ("INSERT INTO sale_payment_voids (id, sale_id, payment_id, method, amount,"
              " reference, captured_by_user_id, captured_at, reason, voided_by_user_id,"
              " voided_at, operation_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)")
    op = new_uuid()
    conn.execute(insert, (new_uuid(), sale_id, new_uuid(), "CASH", "1", None, new_uuid(), "t",
                          "motivo", new_uuid(), "t", op))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, (new_uuid(), sale_id, new_uuid(), "CASH", "1", None, new_uuid(),
                              "t", "motivo", new_uuid(), "t", op))


def test_356_is_registered_in_the_official_engine():
    from migrations.engine import MIGRATIONS

    registered = {(m.version, m.module) for m in MIGRATIONS}
    assert ("356", "migrations.standalone.356_sale_payment_operation_id") in registered
