"""486 — conciliación de liquidaciones del procesador (SDLC-PAY-019).

La conciliación existente es sólo bancaria. Esta migración agrega dónde seguir
cada cobro con el procesador hasta su liquidación y conciliación:

- `processor_settlement_imports`: cada CSV de liquidación importado, con su
  huella SHA-256 ÚNICA por proveedor (el mismo archivo no entra dos veces);
- `processor_settlement_lines`: los renglones tal como vinieron y a qué cobro
  se aplicaron;
- `processor_captures`: un renglón por pago de venta con el procesador
  (`sale_payment_id` ÚNICO) con su estado CAPTURED → AWAITING_SETTLEMENT →
  SETTLED → RECONCILED o de excepción, y las dimensiones de los reportes.

Importes como TEXT Decimal. Sólo agrega; no toca datos. Idempotente.
Reversa: quitar las tres tablas junto con revertir el código del ítem.
"""
from __future__ import annotations

_UUID = "length({0})=36 AND lower({0})={0} AND substr({0},15,1)='7'"
_STATUSES = ("'CAPTURED','AWAITING_SETTLEMENT','SETTLED','RECONCILED',"
             "'MISSING_PROVIDER_TRANSACTION','SETTLEMENT_MISMATCH','DUPLICATE_REFERENCE',"
             "'UNKNOWN_FEE','PARTIAL_REFUND','MANUAL_REVIEW_REQUIRED'")

_DDL = (
    f"""
    CREATE TABLE IF NOT EXISTS processor_settlement_imports (
        id            TEXT NOT NULL PRIMARY KEY CHECK({_UUID.format('id')}),
        operation_id  TEXT NOT NULL UNIQUE,
        provider      TEXT NOT NULL,
        file_sha256   TEXT NOT NULL CHECK(length(file_sha256)=64),
        file_name     TEXT NOT NULL DEFAULT '',
        rows_read     INTEGER NOT NULL,
        rows_skipped  INTEGER NOT NULL,
        missing_cutoff TEXT,
        imported_by   TEXT NOT NULL,
        imported_at   TEXT NOT NULL,
        UNIQUE (provider, file_sha256)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS processor_settlement_lines (
        id                 TEXT NOT NULL PRIMARY KEY CHECK({_UUID.format('id')}),
        import_id          TEXT NOT NULL REFERENCES processor_settlement_imports(id),
        row_number         INTEGER NOT NULL,
        record_type        TEXT NOT NULL CHECK(record_type IN ('SETTLEMENT','REFUND','CHARGEBACK')),
        source_id          TEXT,
        external_reference TEXT,
        gross_amount       TEXT NOT NULL,
        fee_amount         TEXT,
        net_amount         TEXT,
        currency           TEXT NOT NULL CHECK(length(currency)=3),
        transaction_date   TEXT,
        settlement_date    TEXT,
        pos_id             TEXT,
        store_id           TEXT,
        capture_id         TEXT,
        outcome            TEXT NOT NULL
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS processor_captures (
        id                  TEXT NOT NULL PRIMARY KEY CHECK({_UUID.format('id')}),
        sale_payment_id     TEXT NOT NULL UNIQUE,
        sale_id             TEXT NOT NULL,
        provider            TEXT NOT NULL,
        method              TEXT NOT NULL,
        reference           TEXT,
        provider_payment_id TEXT,
        amount              TEXT NOT NULL CHECK(CAST(amount AS NUMERIC) > 0),
        currency            TEXT NOT NULL CHECK(length(currency)=3),
        captured_at         TEXT NOT NULL,
        branch_id           TEXT,
        cash_session_id     TEXT,
        workstation_id      TEXT,
        cashier_user_id     TEXT,
        terminal_id         TEXT,
        status              TEXT NOT NULL CHECK(status IN ({_STATUSES})),
        detail              TEXT,
        settlement_line_id  TEXT,
        settled_gross       TEXT,
        settled_fee         TEXT,
        settled_net         TEXT,
        settlement_date     TEXT,
        payout_operation_id TEXT,
        resolved_by         TEXT,
        resolution_note     TEXT,
        updated_at          TEXT NOT NULL,
        version             INTEGER NOT NULL DEFAULT 0
    )
    """,
)

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_processor_captures_status ON processor_captures(status)",
    "CREATE INDEX IF NOT EXISTS idx_processor_captures_reference"
    " ON processor_captures(reference)",
    "CREATE INDEX IF NOT EXISTS idx_processor_settlement_lines_import"
    " ON processor_settlement_lines(import_id)",
)


def run(conn) -> None:
    for ddl in _DDL:
        conn.execute(ddl)
    for ddl in _INDEXES:
        conn.execute(ddl)
    conn.commit()


up = run
