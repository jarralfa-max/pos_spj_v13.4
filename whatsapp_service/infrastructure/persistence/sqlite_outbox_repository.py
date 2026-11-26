# infrastructure/persistence/sqlite_outbox_repository.py — WA-17
"""Implementación SQLite de `WhatsAppOutboxRepository` contra
`whatsapp_outbox` (migración 243). Mismo patrón de "claim no atómico
entre procesos" ya documentado y aceptado en `sqlite_inbox_repository.py`
(WA-6) — un solo proceso microservicio hoy.

SDLC-WA-006: con el despachador corriendo en cada proceso (`--workers 2`),
el reclamo pasa a ser exclusivo: un UPDATE condicionado al número de intentos
leído, más un plazo de reclamo (`next_retry_at`) que deja fuera al mensaje
mientras se envía. Las filas con `$.source` las encola y drena el ERP (avisos
de Pedidos, SDLC-ORD-006); el canal no las toca para no enviar dos veces el
mismo aviso."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from whatsapp_service.domain.whatsapp.entities.outbox_message import OutboxMessage
from whatsapp_service.domain.whatsapp.enums import OutboxMessageStatus

_COLUMNS = (
    "id, message_id, conversation_id, channel_number_id, destination_phone, payload_json, "
    "template_name, operation_id, status, attempts, last_error, next_retry_at, created_at, processed_at"
)


def _from_row(row) -> OutboxMessage:
    return OutboxMessage(
        id=row[0],
        message_id=row[1],
        conversation_id=row[2],
        channel_number_id=row[3],
        destination_phone=row[4],
        payload_json=row[5],
        template_name=row[6],
        operation_id=row[7],
        status=OutboxMessageStatus(row[8]),
        attempts=row[9],
        last_error=row[10],
        next_retry_at=datetime.fromisoformat(row[11]) if row[11] else None,
        created_at=datetime.fromisoformat(row[12]),
        processed_at=datetime.fromisoformat(row[13]) if row[13] else None,
    )


# Tiempo que un mensaje reclamado queda fuera de `claim_due` mientras se envía.
CLAIM_LEASE_SECONDS = 300


class SqliteWhatsAppOutboxRepository:
    def __init__(self, conn) -> None:
        self._conn = conn

    def get_by_id(self, message_id: str) -> Optional[OutboxMessage]:
        row = self._conn.execute(
            f"SELECT {_COLUMNS} FROM whatsapp_outbox WHERE id=?", (message_id,)
        ).fetchone()
        return _from_row(row) if row else None

    def get_by_operation_id(self, operation_id: str) -> Optional[OutboxMessage]:
        row = self._conn.execute(
            f"SELECT {_COLUMNS} FROM whatsapp_outbox WHERE operation_id=?", (operation_id,)
        ).fetchone()
        return _from_row(row) if row else None

    def claim_due(self, limit: int = 10) -> List[OutboxMessage]:
        now = datetime.now(timezone.utc)
        rows = self._conn.execute(
            f"SELECT {_COLUMNS} FROM whatsapp_outbox WHERE status='PENDING' "
            "AND (next_retry_at IS NULL OR next_retry_at <= ?) "
            "AND json_extract(payload_json, '$.source') IS NULL "
            "ORDER BY created_at LIMIT ?",
            (now.isoformat(), limit),
        ).fetchall()
        claimed: List[OutboxMessage] = []
        for row in rows:
            message = _from_row(row)
            if self.try_claim(message, now=now):
                claimed.append(message)
        return claimed

    def try_claim(self, message: OutboxMessage, *, now: Optional[datetime] = None) -> bool:
        """Reclama `message` sólo si nadie lo reclamó desde que se leyó."""
        read_attempts = message.attempts
        lease_until = (now or datetime.now(timezone.utc)) + timedelta(seconds=CLAIM_LEASE_SECONDS)
        cursor = self._conn.execute(
            "UPDATE whatsapp_outbox SET attempts=?, next_retry_at=? "
            "WHERE id=? AND status='PENDING' AND attempts=?",
            (read_attempts + 1, lease_until.isoformat(), message.id, read_attempts),
        )
        self._conn.commit()
        if cursor.rowcount != 1:
            return False
        message.claim()
        message.next_retry_at = lease_until
        return True

    def save(self, message: OutboxMessage) -> None:
        self._conn.execute(
            "INSERT INTO whatsapp_outbox "
            f"({_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "status=excluded.status, "
            "attempts=excluded.attempts, "
            "last_error=excluded.last_error, "
            "next_retry_at=excluded.next_retry_at, "
            "processed_at=excluded.processed_at",
            (
                message.id,
                message.message_id,
                message.conversation_id,
                message.channel_number_id,
                message.destination_phone,
                message.payload_json,
                message.template_name,
                message.operation_id,
                message.status.value,
                message.attempts,
                message.last_error,
                message.next_retry_at.isoformat() if message.next_retry_at else None,
                message.created_at.isoformat(),
                message.processed_at.isoformat() if message.processed_at else None,
            ),
        )
        self._conn.commit()
