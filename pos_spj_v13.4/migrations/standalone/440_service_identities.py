"""440 — Identidades de servicio, sus llaves, nonces persistentes y auditoría (SDLC-WA-009).

Decisión del responsable (2026-11-02): la identidad de servicio del canal
WhatsApp vive en una TABLA PROPIA, no en `usuarios` con un rol técnico.

* `service_identities`: quién llama (código estable, p. ej. `whatsapp-channel`),
  estado ACTIVE/REVOKED y la lista explícita de permisos mínimos que tiene.
* `service_identity_keys`: llaves HMAC por `kid`. El secreto NO se guarda aquí:
  sólo la referencia al almacén de secretos. Varias llaves ACTIVE a la vez
  permiten rotar sin corte (se emite la nueva, se cambia el canal, se revoca la
  vieja).
* `service_request_nonces`: nonces vistos dentro de la ventana; persisten, así
  que un reinicio no reabre la repetición y varios procesos comparten la tabla.
* `service_identity_events`: rastro de autenticaciones y de la gestión de
  llaves, con el `correlation_id` de la solicitud.

Siembra la identidad `whatsapp-channel` (sin llaves: el secreto se emite con
`ServiceIdentityAdmin.issue_key`, nunca en una migración). Idempotente.
"""

from __future__ import annotations

import json
import logging

from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.migrations.440")

WHATSAPP_CHANNEL = "whatsapp-channel"

#: Permisos mínimos del canal: crear pedidos (con entrega) y cotizaciones.
WHATSAPP_CHANNEL_PERMISSIONS = (
    "DELIVERY.pedido.crear",
    "DELIVERY.pedido.editar_borrador",
    "COTIZACIONES.crear",
)


def run(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS service_identities (
            id               TEXT NOT NULL PRIMARY KEY,
            service_code     TEXT NOT NULL UNIQUE,
            display_name     TEXT NOT NULL,
            status           TEXT NOT NULL DEFAULT 'ACTIVE'
                             CHECK (status IN ('ACTIVE','REVOKED')),
            permissions_json TEXT NOT NULL DEFAULT '[]',
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            revoked_at       TEXT,
            revoked_by       TEXT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS service_identity_keys (
            id           TEXT NOT NULL PRIMARY KEY,
            identity_id  TEXT NOT NULL REFERENCES service_identities(id),
            key_id       TEXT NOT NULL UNIQUE,
            secret_ref   TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'ACTIVE'
                         CHECK (status IN ('ACTIVE','REVOKED')),
            created_at   TEXT NOT NULL DEFAULT (datetime('now')),
            revoked_at   TEXT
        )""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_service_identity_keys_identity"
                 " ON service_identity_keys(identity_id)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS service_request_nonces (
            service_code TEXT NOT NULL,
            nonce        TEXT NOT NULL,
            expires_at   INTEGER NOT NULL,
            PRIMARY KEY (service_code, nonce)
        )""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_service_request_nonces_expiry"
                 " ON service_request_nonces(expires_at)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS service_identity_events (
            id             TEXT NOT NULL PRIMARY KEY,
            identity_id    TEXT,
            service_code   TEXT NOT NULL,
            event          TEXT NOT NULL,
            key_id         TEXT,
            correlation_id TEXT,
            detail         TEXT,
            occurred_at    TEXT NOT NULL DEFAULT (datetime('now'))
        )""")
    if conn.execute("SELECT 1 FROM service_identities WHERE service_code=?",
                    (WHATSAPP_CHANNEL,)).fetchone() is None:
        conn.execute(
            "INSERT INTO service_identities (id, service_code, display_name, permissions_json)"
            " VALUES (?,?,?,?)",
            (new_uuid(), WHATSAPP_CHANNEL, "Canal WhatsApp",
             json.dumps(list(WHATSAPP_CHANNEL_PERMISSIONS))))
    conn.commit()
    logger.info("440: identidades de servicio listas.")


up = run
