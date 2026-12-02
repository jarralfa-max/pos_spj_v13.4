"""Vínculo número de WhatsApp → cliente del maestro (SDLC-WA-034).

Tras registrar al cliente con el caso de uso de Clientes, el canal vincula su
identidad (`whatsapp_identities`, esquema del canal) con `customers.id`. Es la
única escritura de esta tabla desde el ERP; el canal la lee para reconocer al
cliente en su siguiente mensaje.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from backend.shared.ids import new_uuid


def normalized_phone(phone: str) -> str:
    """Sólo dígitos (E.164 sin «+»), igual que el `wa_id` que manda Meta."""
    return re.sub(r"\D", "", phone or "")


class SqliteWhatsAppIdentityLinkRepository:
    def __init__(self, connection) -> None:
        self._conn = connection

    def link(self, *, phone: str, customer_id: str) -> str:
        numero = normalized_phone(phone)
        if not numero:
            raise ValueError("Teléfono vacío")
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        fila = self._conn.execute(
            "SELECT id FROM whatsapp_identities WHERE wa_id=?", (numero,)).fetchone()
        if fila is not None:
            self._conn.execute(
                "UPDATE whatsapp_identities SET customer_id=?, normalized_phone=?,"
                " identity_status='RESOLVED', last_seen_at=?, updated_at=? WHERE id=?",
                (customer_id, numero, ahora, ahora, fila[0]))
            return str(fila[0])
        identidad = new_uuid()
        self._conn.execute(
            "INSERT INTO whatsapp_identities (id, wa_id, normalized_phone, customer_id,"
            " identity_status, first_seen_at, last_seen_at, created_at, updated_at)"
            " VALUES (?,?,?,?, 'RESOLVED', ?,?,?,?)",
            (identidad, numero, numero, customer_id, ahora, ahora, ahora, ahora))
        return identidad

    def customer_for_phone(self, phone: str) -> str | None:
        fila = self._conn.execute(
            "SELECT customer_id FROM whatsapp_identities WHERE wa_id=?"
            " AND customer_id IS NOT NULL AND identity_status <> 'BLOCKED'",
            (normalized_phone(phone),)).fetchone()
        return str(fila[0]) if fila else None
