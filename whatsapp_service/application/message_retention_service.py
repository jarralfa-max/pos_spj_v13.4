# application/message_retention_service.py — SDLC-WA-011
"""
Purga de mensajes del canal vencidos según `MessageRetentionPolicy`.

Borra lo que guarda texto de mensajes o datos del cliente y ya pasó la
retención (7 días por omisión, decisión del responsable 2026-11-02):

- `message_log` (base de conversaciones): contenido de cada mensaje y teléfono.
- `ai_intent_log` (base del ERP): bitácora de la IA.

Cada purga deja un evento `WA_MESSAGE_RETENTION_PURGED` en `wa_event_log`
con los conteos, el corte y la política (sin datos del cliente): la purga
queda auditada. El canal todavía no guarda archivos de media (SDLC-WA-027);
`media_days` ya forma parte de la política y del evento para cuando existan.

Las fechas de las tablas vienen de `datetime('now')` de SQLite: texto UTC
`YYYY-MM-DD HH:MM:SS`; el corte se compara en ese mismo formato.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

logger = logging.getLogger("wa.retention")

EVENT_RETENTION_PURGED = "WA_MESSAGE_RETENTION_PURGED"


def _sqlite_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class MessageRetentionService:
    def __init__(self, *, conversation_db, erp_db, events, policy) -> None:
        self._conversation_db = conversation_db
        self._erp_db = erp_db
        self._events = events
        self._policy = policy

    def purge(self, now: Optional[datetime] = None) -> Dict[str, int]:
        now = now or datetime.now(timezone.utc)
        policy = self._policy() if callable(self._policy) else self._policy
        cutoff = _sqlite_utc(now - timedelta(days=policy.message_days))

        deleted = {
            "message_log": self._delete(self._conversation_db, "message_log", "timestamp", cutoff),
            "ai_intent_log": self._delete(self._erp_db, "ai_intent_log", "created_at", cutoff),
        }
        if self._events is not None:
            self._events.emit(EVENT_RETENTION_PURGED, {
                **deleted, "cutoff": cutoff,
                "message_days": policy.message_days, "media_days": policy.media_days,
            })
        logger.info("Retención del canal: purgados %s (anteriores a %s)", deleted, cutoff)
        return deleted

    @staticmethod
    def _delete(conn, table: str, column: str, cutoff: str) -> int:
        cursor = conn.execute(f"DELETE FROM {table} WHERE {column} < ?", (cutoff,))
        conn.commit()
        return int(cursor.rowcount or 0)
