"""460 — Intenciones de pago del contexto Pagos (SDLC-PAY-007, 2026-12-01).

No existía dónde guardar una intención de cobro con proveedor: el único modelo
de pago era el `SalePayment` inmutable de Ventas, sin estado. Esta migración
crea `payment_intents` (diseño en `docs/architecture/
MERCADO_PAGO_INTEGRATION_DATA_MODEL.md` §2):

- `id` UUIDv7, que también es la referencia externa opaca hacia el proveedor;
- `operation_id` UNIQUE (el clic, SDLC-ARQ-IDEM-001) e `idempotency_key`
  UNIQUE (la que se manda al proveedor; un reintento usa la misma);
- importe congelado como TEXT Decimal y moneda;
- una sola intención VIVA por venta/pedido (índice parcial sobre los estados
  CREATED/PENDING/UNKNOWN);
- un `provider_payment_id` no respalda dos intenciones;
- `version` para concurrencia optimista.

Además siembra el flag `pagos.mercado_pago` APAGADO: el cobro con proveedor
se enciende por sucursal con una regla de ámbito SUCURSAL en Configuración →
Feature Flags, y el backend lo verifica antes de crear cada intención.

Sólo agrega; no toca ningún dato existente. Idempotente.

Reversa: quitar la tabla `payment_intents`, sus índices y el flag
`pagos.mercado_pago` junto con revertir el código del ítem.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.460")

FLAG_CODE = "pagos.mercado_pago"

_UUID = "length({0})=36 AND lower({0})={0} AND substr({0},15,1)='7'"
_STATUSES = ("'CREATED','PENDING','APPROVED','REJECTED','CANCELLED','EXPIRED',"
             "'REFUNDED','REVIEW_REQUIRED','UNKNOWN'")

_DDL = f"""
    CREATE TABLE IF NOT EXISTS payment_intents (
        id                      TEXT NOT NULL PRIMARY KEY CHECK({_UUID.format('id')}),
        operation_id            TEXT UNIQUE,
        idempotency_key         TEXT NOT NULL UNIQUE CHECK(trim(idempotency_key)<>''),
        aggregate_type          TEXT NOT NULL CHECK(aggregate_type IN ('SALE','WHATSAPP_ORDER')),
        aggregate_id            TEXT NOT NULL CHECK(trim(aggregate_id)<>''),
        branch_id               TEXT,
        channel                 TEXT NOT NULL,
        method                  TEXT NOT NULL,
        purpose                 TEXT NOT NULL,
        amount                  TEXT NOT NULL CHECK(CAST(amount AS NUMERIC) > 0),
        currency                TEXT NOT NULL CHECK(length(currency)=3),
        status                  TEXT NOT NULL CHECK(status IN ({_STATUSES})),
        provider                TEXT,
        provider_preference_id  TEXT,
        provider_order_id       TEXT,
        provider_payment_id     TEXT,
        checkout_url            TEXT,
        status_detail           TEXT,
        expires_at              TEXT,
        created_by              TEXT,
        created_at              TEXT NOT NULL,
        updated_at              TEXT NOT NULL,
        version                 INTEGER NOT NULL DEFAULT 0
    )
"""

_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_intents_live_aggregate"
    " ON payment_intents(aggregate_type, aggregate_id)"
    " WHERE status IN ('CREATED','PENDING','UNKNOWN')",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_intents_provider_payment"
    " ON payment_intents(COALESCE(provider,''), provider_payment_id)"
    " WHERE provider_payment_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_intents_provider_order"
    " ON payment_intents(COALESCE(provider,''), provider_order_id)"
    " WHERE provider_order_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_payment_intents_aggregate"
    " ON payment_intents(aggregate_type, aggregate_id)",
    "CREATE INDEX IF NOT EXISTS idx_payment_intents_status ON payment_intents(status)",
)


def run(conn) -> None:
    conn.execute(_DDL)
    for ddl in _INDEXES:
        conn.execute(ddl)
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ff_flags'"
                    ).fetchone() is not None:
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.execute(
            "INSERT OR IGNORE INTO ff_flags (id, code, name, description, default_enabled,"
            " active, created_at, updated_at) VALUES (?,?,?,?,0,1,?,?)",
            (new_uuid(), FLAG_CODE, "Pagos: cobro con Mercado Pago",
             "Apagado por omisión. Enciéndelo por sucursal con una regla de ámbito Sucursal.",
             ahora, ahora))
    conn.commit()
    logger.info("460: intenciones de pago listas.")


up = run
