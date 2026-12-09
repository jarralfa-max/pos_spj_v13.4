# application/message_retention_service.py — SDLC-WA-011
"""
Purga de mensajes y bitácoras del canal vencidos según `MessageRetentionPolicy`.

Texto de mensajes (`message_days`, 90 días por omisión, decisión 2026-12-08):

- `message_log` (base de conversaciones): contenido de cada mensaje y teléfono.
- `ai_intent_log` (base del ERP): bitácora de la IA.

Bitácoras del canal (`log_days`, 90 días por omisión, decisión 2026-12-08):

- `wa_event_log` (base del ERP): eventos del canal.
- `whatsapp_webhook_deliveries` (base del ERP): entregas aceptadas del webhook
  (SDLC-WA-010). Sólo se borra lo vencido; las tablas se conservan
  (su eliminación es SDLC-WA-021).

Cada purga deja un evento `WA_MESSAGE_RETENTION_PURGED` en `wa_event_log`
con los conteos, los cortes y la política (sin datos del cliente): la purga
queda auditada. El evento se escribe DESPUÉS de purgar `wa_event_log`, así
que nunca se borra a sí mismo. El canal todavía no guarda archivos de media
(SDLC-WA-027); `media_days` ya forma parte de la política y del evento.

Borrado por lotes (`batch_size` filas por transacción) hasta que no queda
nada vencido: no bloquea la base con un DELETE enorme, y repetir la purga es
idempotente (la segunda corrida borra 0).

Formato de fechas: las tablas mezclan `datetime('now')` de SQLite (texto UTC
`YYYY-MM-DD HH:MM:SS`), ISO 8601 con zona (`received_at` del registro de
entregas) e ISO 8601 sin zona (`WAEventEmitter`, hora local). Comparar texto
contra texto daría cortes equivocados entre formatos, así que la comparación
es por `julianday()`: SQLite entiende los tres (la hora sin zona la toma como
UTC; con 90 días de retención el desfase de la zona horaria es irrelevante).
Una fecha nula o ilegible NO se borra.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

logger = logging.getLogger("wa.retention")

EVENT_RETENTION_PURGED = "WA_MESSAGE_RETENTION_PURGED"

#: Filas por transacción de borrado.
PURGE_BATCH_SIZE = 500


def _sqlite_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class MessageRetentionService:
    def __init__(self, *, conversation_db, erp_db, events, policy,
                 batch_size: int = PURGE_BATCH_SIZE) -> None:
        self._conversation_db = conversation_db
        self._erp_db = erp_db
        self._events = events
        self._policy = policy
        self._batch_size = max(1, int(batch_size))

    def purge(self, now: Optional[datetime] = None) -> Dict[str, int]:
        now = now or datetime.now(timezone.utc)
        policy = self._policy() if callable(self._policy) else self._policy
        cutoff = _sqlite_utc(now - timedelta(days=policy.message_days))
        log_cutoff = _sqlite_utc(now - timedelta(days=policy.log_days))

        deleted = {
            "message_log": self._delete(self._conversation_db, "message_log", "timestamp", cutoff),
            "ai_intent_log": self._delete(self._erp_db, "ai_intent_log", "created_at", cutoff),
            "wa_event_log": self._delete(self._erp_db, "wa_event_log", "timestamp", log_cutoff),
            "whatsapp_webhook_deliveries": self._delete(
                self._erp_db, "whatsapp_webhook_deliveries", "received_at", log_cutoff),
        }
        if self._events is not None:
            self._events.emit(EVENT_RETENTION_PURGED, {
                **deleted, "cutoff": cutoff, "log_cutoff": log_cutoff,
                "message_days": policy.message_days, "media_days": policy.media_days,
                "log_days": policy.log_days,
            })
        logger.info("Retención del canal: purgados %s (mensajes anteriores a %s, bitácoras anteriores a %s)",
                    deleted, cutoff, log_cutoff)
        return deleted

    def _delete(self, conn, table: str, column: str, cutoff: str) -> int:
        # `table`/`column` son constantes de esta clase, nunca entrada externa.
        sql = (f"DELETE FROM {table} WHERE rowid IN ("
               f"SELECT rowid FROM {table} WHERE julianday({column}) < julianday(?) LIMIT ?)")
        total = 0
        while True:
            cursor = conn.execute(sql, (cutoff, self._batch_size))
            conn.commit()
            count = int(cursor.rowcount or 0)
            total += count
            if count < self._batch_size:
                return total
