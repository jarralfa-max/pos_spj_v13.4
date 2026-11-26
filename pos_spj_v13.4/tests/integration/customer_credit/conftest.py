"""Shared fixtures for Customer Credit integration tests (CRM-8)."""

import importlib
import sqlite3

import pytest

_run_188 = importlib.import_module(
    "migrations.standalone.188_customer_credit_bounded_context_schema").run

# Minimal legacy cuentas_por_cobrar shape (real columns from
# migrations/m000_base_schema.py) — CustomerAccountsReceivableSummaryQuery
# reads this table read-only; it does not own it.
_CXC_DDL = """
CREATE TABLE IF NOT EXISTS cuentas_por_cobrar (
    id TEXT NOT NULL PRIMARY KEY,
    cliente_id TEXT NOT NULL,
    venta_id TEXT,
    folio TEXT,
    monto_original REAL NOT NULL,
    saldo_pendiente REAL NOT NULL,
    estado TEXT DEFAULT 'pendiente',
    sucursal_id TEXT,
    fecha DATETIME DEFAULT (datetime('now')),
    fecha_pago DATETIME
)
"""


# SDLC-CRED-001: la única fuente del saldo es `receivables` (Finanzas). Sólo
# las columnas que lee `CustomerAccountsReceivableSummaryQuery`.
_RECEIVABLES_DDL = """
CREATE TABLE IF NOT EXISTS receivables (
    id TEXT NOT NULL PRIMARY KEY,
    customer_id TEXT NOT NULL,
    outstanding_amount TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN'
)
"""


def add_receivable(conn, customer_id, amount, issue_date, *, status="OPEN", due_date=None):
    from backend.shared.ids import new_uuid
    conn.execute("INSERT INTO receivables (id, customer_id, outstanding_amount, issue_date,"
                 " due_date, status) VALUES (?,?,?,?,?,?)",
                 (new_uuid(), customer_id, str(amount), issue_date, due_date, status))
    conn.commit()


@pytest.fixture
def cc_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    # CRM-43: la elegibilidad lee tipo y estatus del cliente en el maestro.
    from backend.infrastructure.db.schema.customers_crm_schema import (
        create_customers_crm_schema,
    )
    create_customers_crm_schema(conn)
    _run_188(conn)
    conn.execute(_CXC_DDL)
    conn.execute(_RECEIVABLES_DDL)
    conn.commit()
    yield conn
    conn.close()
