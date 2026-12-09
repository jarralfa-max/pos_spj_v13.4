"""Sales/POS bounded context — born-clean UUIDv7 schema (single source of
truth). Mirrors backend/infrastructure/db/schema/inventory_schema.py's
conventions exactly.

Rules (REGLA CERO / §8 / §9):
- Every id is ``TEXT NOT NULL PRIMARY KEY`` holding a lowercase UUIDv7 (PostgreSQL: UUID).
- quantity / price / discount / tax / total columns are ``TEXT`` decimal
  strings (PostgreSQL: NUMERIC); no REAL — floats are forbidden. Conversion
  to/from ``Decimal`` happens in the repository layer (POS-5, not built yet),
  never in SQL.
- Structural idempotency: UNIQUE(operation_id) on ``sales`` (§39 — 'evita
  ventas... duplicadas'), UNIQUE(event_id) on ``sales_outbox``.
- Status/enum values are NOT enforced via SQL CHECK — the domain layer
  (``backend/domain/sales/enums.py`` + policies) is the single source of
  truth for valid transitions, matching this repo's own established
  convention (confirmed: inventory_schema.py has zero enum CHECK
  constraints either, despite also being a "born-clean" schema).
  EXCEPCIÓN (SDLC-ARQ-IDEM-005, migración 527): ``sales.status`` sí se
  restringe a los valores de ``SaleStatus`` con triggers (el CHECK de una
  tabla existente no se puede agregar sin reconstruirla). Las transiciones
  siguen siendo del dominio; la base sólo rechaza un estado que no existe.

Canonical English names (``sales``, ``sale_lines``) do NOT collide with the
legacy operational tables this bounded context does not touch or replace
yet (``ventas``, ``detalles_venta`` — see ``migrations/m000_base_schema.py``
``_create_ventas``, still REAL-typed money).

CORRECCIÓN (2026-09-08): este docstring decía que ``ventas`` era "the only
live write path per docs/refactor/SALES-0_auditoria.md". Fue cierto en
SALES-4 y dejó de serlo en SALES-19..22, cuando ``modulos/ventas.py`` se
borró y ``sales_pos`` pasó a ser la única pantalla de POS viva: hoy una
venta cobrada en el POS persiste AQUÍ, vía ``CheckoutSaleUseCase`` ->
``SalesUnitOfWork``. La tabla legacy sigue recibiendo el tráfico de la API
REST, cotizaciones, pedidos, anticipos y Delivery, y sigue siendo la que
leen BI, forecasting e historial de cliente — es decir, los dos modelos
están vivos a la vez y sin puente. La brecha está medida y congelada en
``tests/architecture/test_sales_persistence_split_ratchet.py``.

``payments``/``sale_refunds``
are ALREADY legacy table names taken by ``_create_ventas`` — this schema
uses ``sale_payments`` if/when a payments table is needed by a future phase,
never the bare ``payments`` name.

Only a migration in ``migrations/`` may execute this DDL.
"""

from __future__ import annotations

SALES_TABLES: tuple[str, ...] = (
    "sales",
    "sale_lines",
    "sale_payments",
    "sale_payment_voids",
    "sale_receipt_snapshots",
    "sale_coupons",
    "sale_returns",
    "sale_invoice_requests",
    "sales_outbox",
    "sales_processed_operations",
)

_DDL = (
    # ── Sale aggregate root (backend/domain/sales/entities.py::Sale) ───────
    """
    CREATE TABLE IF NOT EXISTS sales (
        id TEXT NOT NULL PRIMARY KEY,
        branch_id TEXT NOT NULL,
        cashier_user_id TEXT NOT NULL,
        operation_id TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL DEFAULT 'DRAFT',   -- DRAFT | ACTIVE | SUSPENDED | CHECKOUT_PENDING | PAYMENT_PENDING | COMPLETED | CANCELLED | RETURNED_PARTIALLY | RETURNED_FULLY | REVERSED
        sale_number TEXT,
        workstation_id TEXT,
        cash_session_id TEXT,
        customer_id TEXT,
        channel TEXT NOT NULL DEFAULT 'POS',
        currency_code TEXT NOT NULL DEFAULT 'MXN',
        gross_subtotal TEXT NOT NULL DEFAULT '0',
        discount_total TEXT NOT NULL DEFAULT '0',
        promotion_total TEXT NOT NULL DEFAULT '0',
        coupon_total TEXT NOT NULL DEFAULT '0',
        loyalty_total TEXT NOT NULL DEFAULT '0',
        tax_total TEXT NOT NULL DEFAULT '0',
        rounding_adjustment TEXT NOT NULL DEFAULT '0',
        total TEXT NOT NULL DEFAULT '0',
        sale_level_discount TEXT NOT NULL DEFAULT '0',
        loyalty_redeemed_amount TEXT NOT NULL DEFAULT '0',
        version INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        suspended_at TEXT,
        completed_at TEXT,
        cancelled_at TEXT,
        reversed_at TEXT,
        suspended_by_user_id TEXT,
        suspended_workstation_id TEXT,
        inventory_reservation_id TEXT
    )
    """,
    # ── SaleLine (backend/domain/sales/entities.py::SaleLine) ──────────────
    """
    CREATE TABLE IF NOT EXISTS sale_lines (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        product_id TEXT NOT NULL,
        product_snapshot TEXT NOT NULL DEFAULT '{}',   -- JSON: nombre/sku/unidad al momento de agregar (§11)
        quantity TEXT NOT NULL,
        quantity_unit TEXT NOT NULL DEFAULT 'PZA',
        unit_price TEXT NOT NULL,
        pricing_snapshot_id TEXT,
        discount_total TEXT NOT NULL DEFAULT '0',
        tax_total TEXT NOT NULL DEFAULT '0',
        weight_source TEXT,
        lot_reference TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # ── SalePayment (backend/domain/sales/value_objects/sale_payment.py,
    #    POS-13). "sale_payments", never bare "payments" — that name is
    #    already taken by the legacy `_create_ventas` table (see module
    #    docstring above). ──────────────────────────────────────────────────
    """
    CREATE TABLE IF NOT EXISTS sale_payments (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        method TEXT NOT NULL,   -- CASH | CARD | TRANSFER | CREDIT | MERCADO_PAGO
        amount TEXT NOT NULL,
        reference TEXT,
        captured_by_user_id TEXT NOT NULL,
        captured_at TEXT NOT NULL,
        operation_id TEXT    -- SDLC-ARQ-IDEM-001: clave del intento; NULL en históricos
    )
    """,
    # ── Foto del ticket (2026-10-16, comparativa de tickets): la reimpresión sale
    #    idéntica al original (decisión del usuario), marcada como REIMPRESIÓN ──
    """
    CREATE TABLE IF NOT EXISTS sale_receipt_snapshots (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL UNIQUE REFERENCES sales(id),
        document_type TEXT NOT NULL DEFAULT 'SALE_TICKET',
        template_version_id TEXT,
        layout_json TEXT NOT NULL,
        header_json TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        logo_path TEXT,
        created_at TEXT NOT NULL
    )
    """,
    # ── SalePaymentVoid (2026-10-15, auditoría V02): pagos anulados en cobro ──
    """
    CREATE TABLE IF NOT EXISTS sale_payment_voids (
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
        voided_at TEXT NOT NULL,
        operation_id TEXT    -- el del pago anulado (SDLC-ARQ-IDEM-001)
    )
    """,
    # ── SaleCoupon (2026-10-03): cupones que Fidelidad aprobó para la venta ──
    """
    CREATE TABLE IF NOT EXISTS sale_coupons (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        coupon_instance_id TEXT NOT NULL,
        code TEXT NOT NULL,
        benefit_type TEXT NOT NULL,
        benefit_value TEXT NOT NULL,
        amount TEXT NOT NULL DEFAULT '0',
        applied_at TEXT NOT NULL,
        UNIQUE (sale_id, coupon_instance_id)
    )
    """,
    # ── SaleReturn (backend/domain/sales/value_objects/sale_return.py,
    #    POS-16) — partial-line returns against a COMPLETED sale ───────────
    """
    CREATE TABLE IF NOT EXISTS sale_returns (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        line_id TEXT NOT NULL REFERENCES sale_lines(id),
        quantity TEXT NOT NULL,
        amount TEXT NOT NULL,
        reason TEXT NOT NULL,
        requested_by_user_id TEXT NOT NULL,
        authorized_by_user_id TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    # ── SaleInvoiceRequest (backend/domain/sales/entities.py, POS-18) —
    #    CFDI invoice requests against a completed sale ───────────────────
    """
    CREATE TABLE IF NOT EXISTS sale_invoice_requests (
        id TEXT NOT NULL PRIMARY KEY,
        sale_id TEXT NOT NULL REFERENCES sales(id),
        tax_identifier TEXT NOT NULL,
        legal_name TEXT NOT NULL,
        cfdi_use TEXT NOT NULL,
        requested_by_user_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'REQUESTED',   -- REQUESTED | ISSUED | ERROR | CANCELLED
        uuid_fiscal TEXT,
        error_message TEXT,
        requested_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # ── transactional outbox (§39, master prompt phase POS-4) ──────────────
    """
    CREATE TABLE IF NOT EXISTS sales_outbox (
        id TEXT NOT NULL PRIMARY KEY,
        event_id TEXT NOT NULL UNIQUE,
        event_name TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        operation_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',   -- PENDING | DISPATCHED | DEAD_LETTER
        created_at TEXT NOT NULL,
        dispatched_at TEXT,
        attempt_count INTEGER NOT NULL DEFAULT 0, -- SDLC-SALES-003 (migración 526)
        last_error TEXT
    )
    """,
    # ── operaciones ya aplicadas (SDLC-ARQ-IDEM-002, migración 400) ────────
    # Mismo patrón que `cash_processed_operations` (175): repetir un cobro,
    # devolución o reverso con su `operation_id` devuelve lo ya registrado.
    """
    CREATE TABLE IF NOT EXISTS sales_processed_operations (
        id TEXT NOT NULL PRIMARY KEY,
        operation_id TEXT NOT NULL UNIQUE,
        operation_type TEXT NOT NULL,          -- CHECKOUT | RETURN | REVERSE
        sale_id TEXT NOT NULL,
        request_json TEXT NOT NULL,
        result_json TEXT NOT NULL,
        processed_at TEXT NOT NULL
    )
    """,
)

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_sales_branch_status ON sales(branch_id, status)",
    # Folio comercial único (re-auditoría POS 2026-10-01; migración 288 lo
    # agrega a las bases existentes).
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_sales_sale_number ON sales(sale_number)"
    " WHERE sale_number IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_sales_cashier ON sales(cashier_user_id)",
    "CREATE INDEX IF NOT EXISTS idx_sales_customer ON sales(customer_id)",
    "CREATE INDEX IF NOT EXISTS idx_sales_workstation_status ON sales(workstation_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_sale_lines_sale_id ON sale_lines(sale_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_lines_product_id ON sale_lines(product_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_payments_sale_id ON sale_payments(sale_id)",
    # Un intento de pago, un pago (SDLC-ARQ-IDEM-001; migración 356). Parcial:
    # los pagos anteriores a la 356 no tienen clave.
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_sale_payments_operation_id"
    " ON sale_payments(operation_id) WHERE operation_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_sale_payment_voids_operation_id"
    " ON sale_payment_voids(operation_id) WHERE operation_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_sale_returns_sale_id ON sale_returns(sale_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_returns_line_id ON sale_returns(line_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_invoice_requests_sale_id"
    " ON sale_invoice_requests(sale_id)",
    "CREATE INDEX IF NOT EXISTS idx_sales_outbox_status ON sales_outbox(status)",
)


#: SDLC-PAY-002 — un pago de procesador no anulado, una sola vez. Parcial: sólo
#: Mercado Pago, Tarjeta y Transferencia con referencia (la lista es
#: `REFERENCE_REQUIRED_METHODS`). Compatible con el DELETE+INSERT del repositorio
#: y con las anulaciones: un pago anulado sale de `sale_payments`.
PAYMENT_REFERENCE_INDEX = "uq_sale_payments_processor_reference"
_PAYMENT_REFERENCE_INDEX_WHERE = (
    "method IN ('MERCADO_PAGO','CARD','TRANSFER')"
    " AND reference IS NOT NULL AND TRIM(reference) <> ''"
)


def create_payment_reference_index(conn, *, captured_after: str | None = None) -> None:
    """Fuera de `create_sales_schema` a propósito: ese DDL corre desde la 198, antes
    del respaldo legacy de la 255, que podría traer referencias repetidas.

    `captured_after`: cuando ya hay duplicados históricos, el índice protege lo
    capturado después de esa fecha (la revisión del caso de uso cubre todo)."""
    where = _PAYMENT_REFERENCE_INDEX_WHERE
    if captured_after is not None:
        literal = captured_after.replace("'", "''")
        where += f" AND captured_at > '{literal}'"
    conn.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS {PAYMENT_REFERENCE_INDEX}"
        f" ON sale_payments(method, UPPER(TRIM(reference))) WHERE {where}")


#: Columnas agregadas después del esquema base. `CREATE TABLE IF NOT EXISTS`
#: no toca una tabla que ya existe; sin este paso las bases anteriores se
#: quedarían sin ellas (mismo mecanismo que `pricing_schema`/`hr_schema`).
_UPGRADE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("sale_payments", "operation_id", "TEXT"),
    ("sale_payment_voids", "operation_id", "TEXT"),
    # SDLC-SALES-003 (migración 526): intentos y último error del outbox.
    ("sales_outbox", "attempt_count", "INTEGER NOT NULL DEFAULT 0"),
    ("sales_outbox", "last_error", "TEXT"),
)


def _upgrade_columns(conn) -> None:
    for table, column, ddl in _UPGRADE_COLUMNS:
        existing = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}
        if existing and column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


#: SDLC-ARQ-IDEM-003 (migración 401): una devolución no se reescribe ni se
#: borra; se compensa. El repositorio sólo agrega renglones nuevos.
_TRIGGERS: tuple[str, ...] = (
    "CREATE TRIGGER IF NOT EXISTS trg_sale_returns_append_only_update"
    " BEFORE UPDATE ON sale_returns BEGIN"
    " SELECT RAISE(ABORT, 'sale_returns es append-only: una devolucion no se reescribe');"
    " END",
    "CREATE TRIGGER IF NOT EXISTS trg_sale_returns_append_only_delete"
    " BEFORE DELETE ON sale_returns BEGIN"
    " SELECT RAISE(ABORT, 'sale_returns es append-only: una devolucion no se borra');"
    " END",
)


def _sale_status_triggers() -> tuple[str, ...]:
    """CHECK de `sales.status` (SDLC-ARQ-IDEM-005): sólo valores de `SaleStatus`."""
    from backend.domain.sales.enums import SaleStatus

    validos = ",".join(f"'{s.value}'" for s in SaleStatus)
    mensaje = "estado de venta inexistente (ver SaleStatus)"
    return (
        "CREATE TRIGGER IF NOT EXISTS trg_sales_status_check_insert"
        f" BEFORE INSERT ON sales WHEN NEW.status NOT IN ({validos}) BEGIN"
        f" SELECT RAISE(ABORT, '{mensaje}'); END",
        "CREATE TRIGGER IF NOT EXISTS trg_sales_status_check_update"
        f" BEFORE UPDATE OF status ON sales WHEN NEW.status NOT IN ({validos}) BEGIN"
        f" SELECT RAISE(ABORT, '{mensaje}'); END",
    )


def invalid_sale_status_count(conn) -> int:
    """Ventas ya guardadas con un estado que no existe (el trigger no las toca)."""
    from backend.domain.sales.enums import SaleStatus

    validos = tuple(s.value for s in SaleStatus)
    marcas = ",".join("?" * len(validos))
    return int(conn.execute(
        f"SELECT COUNT(*) FROM sales WHERE status NOT IN ({marcas})", validos).fetchone()[0])


def create_sales_schema(conn) -> None:
    """Create the canonical Sales/POS schema (idempotent). DDL lives only here."""
    for statement in _DDL:
        conn.execute(statement)
    _upgrade_columns(conn)
    for index in _INDEXES:
        conn.execute(index)
    for trigger in _TRIGGERS + _sale_status_triggers():
        conn.execute(trigger)


def drop_sales_schema(conn) -> list[str]:
    dropped: list[str] = []
    for table in reversed(SALES_TABLES):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
        dropped.append(table)
    return dropped
