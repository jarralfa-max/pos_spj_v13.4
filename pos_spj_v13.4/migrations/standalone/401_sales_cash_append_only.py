"""401 — devoluciones y ledger de caja sólo-agregar; un `payment_records` por venta
(SDLC-ARQ-IDEM-003, 2026-11-16).

- `sale_returns` y `cash_ledger_entries`: disparadores que rechazan UPDATE y
  DELETE. Una corrección se compensa con otro renglón (reverso), nunca
  reescribiendo el original. Los de `sale_returns` viven en el esquema canónico
  de Ventas (patrón 288/341/356); los de Caja, aquí (la 175 es su dueña).
- `payment_records`: índice único por `sale_id`. Si una base ya trae ventas con
  dos o más, no se tocan: el índice protege lo registrado después del último
  duplicado y se avisa en el log (mismo criterio que la 384).

Sólo agrega; no reescribe ni borra datos. Idempotente.

Reversa: quitar los disparadores `trg_sale_returns_append_only_*` y
`trg_cash_ledger_entries_append_only_*` y el índice `ux_payment_records_sale`,
junto con revertir el código del ítem.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.401")

PAYMENT_RECORDS_SALE_INDEX = "ux_payment_records_sale"

_CASH_LEDGER_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS trg_cash_ledger_entries_append_only_update"
    " BEFORE UPDATE ON cash_ledger_entries BEGIN"
    " SELECT RAISE(ABORT, 'cash_ledger_entries es append-only: compensa con un reverso');"
    " END",
    "CREATE TRIGGER IF NOT EXISTS trg_cash_ledger_entries_append_only_delete"
    " BEFORE DELETE ON cash_ledger_entries BEGIN"
    " SELECT RAISE(ABORT, 'cash_ledger_entries es append-only: compensa con un reverso');"
    " END",
)


def _has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _payment_records_index(conn) -> None:
    last_duplicate = conn.execute(
        "SELECT MAX(recorded_at) FROM payment_records WHERE sale_id IN"
        " (SELECT sale_id FROM payment_records GROUP BY sale_id HAVING COUNT(*) > 1)"
    ).fetchone()[0]
    where = ""
    if last_duplicate is not None:
        literal = str(last_duplicate).replace("'", "''")
        where = f" WHERE recorded_at > '{literal}'"
        logger.warning("401: hay ventas con más de un payment_records (último %s); no se "
                       "tocan y el índice protege desde esa fecha.", last_duplicate)
    conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {PAYMENT_RECORDS_SALE_INDEX}"
                 f" ON payment_records(sale_id){where}")


def run(conn) -> None:
    if _has_table(conn, "sales"):
        from backend.infrastructure.db.schema.sales_schema import create_sales_schema
        create_sales_schema(conn)
    if _has_table(conn, "cash_ledger_entries"):
        for statement in _CASH_LEDGER_TRIGGERS:
            conn.execute(statement)
    if _has_table(conn, "payment_records"):
        _payment_records_index(conn)
    conn.commit()
    logger.info("401: devoluciones y ledger de caja sólo-agregar; payment_records único.")


up = run
