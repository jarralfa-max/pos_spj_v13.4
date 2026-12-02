"""461 — Inbox durable de notificaciones de proveedores de pago (SDLC-PAY-010).

El backend no tenía receptor de webhooks; el del microservicio respondía 200
sin persistir. Esta migración crea `payment_provider_events`
(`MERCADO_PAGO_INTEGRATION_DATA_MODEL.md` §2):

- una fila por notificación verificada, guardada ANTES de responder 200;
- `UNIQUE(provider, notification_id)`: un reenvío no se procesa dos veces;
- `status` RECEIVED → PROCESSED | IGNORED | DEAD, con `attempts`,
  `next_attempt_at` (backoff) y `last_error` para el worker;
- `payload_json` es el cuerpo ya firmado por el proveedor; no lleva tokens.

Sólo agrega; idempotente. Reversa: quitar la tabla y sus índices junto con
revertir el código del ítem.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.461")

_UUID = "length({0})=36 AND lower({0})={0} AND substr({0},15,1)='7'"

_DDL = f"""
    CREATE TABLE IF NOT EXISTS payment_provider_events (
        id                TEXT NOT NULL PRIMARY KEY CHECK({_UUID.format('id')}),
        provider          TEXT NOT NULL,
        notification_id   TEXT NOT NULL CHECK(trim(notification_id)<>''),
        request_id        TEXT,
        topic             TEXT NOT NULL,
        action            TEXT,
        resource_id       TEXT NOT NULL CHECK(trim(resource_id)<>''),
        signature_valid   INTEGER NOT NULL CHECK(signature_valid IN (0,1)),
        payload_json      TEXT NOT NULL,
        status            TEXT NOT NULL DEFAULT 'RECEIVED'
                          CHECK(status IN ('RECEIVED','PROCESSED','IGNORED','DEAD')),
        attempts          INTEGER NOT NULL DEFAULT 0,
        next_attempt_at   TEXT,
        last_error        TEXT,
        received_at       TEXT NOT NULL,
        processed_at      TEXT,
        UNIQUE(provider, notification_id)
    )
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_payment_provider_events_pending"
    " ON payment_provider_events(status, next_attempt_at)",
    "CREATE INDEX IF NOT EXISTS idx_payment_provider_events_resource"
    " ON payment_provider_events(provider, resource_id)",
)


def run(conn) -> None:
    conn.execute(_DDL)
    for ddl in _INDEXES:
        conn.execute(ddl)
    conn.commit()
    logger.info("461: inbox de notificaciones de pago listo.")


up = run
