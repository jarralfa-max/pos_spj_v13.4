# domain/whatsapp/value_objects/message_retention_policy.py — SDLC-WA-011
"""Cuántos días se conservan los mensajes del canal, sus archivos de media y
las bitácoras del canal.

Decisiones del responsable:

- 2026-11-02: configurable; ninguna conversación tiene obligación de
  conservarse. La media se conserva 7 días.
- 2026-12-08: el TEXTO de los mensajes se conserva 90 días por omisión
  (configurable); `wa_event_log` y `whatsapp_webhook_deliveries` también se
  purgan por retención, 90 días por omisión (configurable, mismo criterio).
"""
from __future__ import annotations

from dataclasses import dataclass

#: Texto de los mensajes (`message_log`, `ai_intent_log`). Decisión 2026-12-08.
DEFAULT_MESSAGE_RETENTION_DAYS = 90
#: Archivos de media (aún no se guardan, SDLC-WA-027). Decisión 2026-11-02.
DEFAULT_MEDIA_RETENTION_DAYS = 7
#: Bitácoras del canal (`wa_event_log`, `whatsapp_webhook_deliveries`). Decisión 2026-12-08.
DEFAULT_LOG_RETENTION_DAYS = 90


@dataclass(frozen=True)
class MessageRetentionPolicy:
    message_days: int = DEFAULT_MESSAGE_RETENTION_DAYS
    media_days: int = DEFAULT_MEDIA_RETENTION_DAYS
    log_days: int = DEFAULT_LOG_RETENTION_DAYS

    def __post_init__(self) -> None:
        for name in ("message_days", "media_days", "log_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} debe ser un entero positivo de días")
