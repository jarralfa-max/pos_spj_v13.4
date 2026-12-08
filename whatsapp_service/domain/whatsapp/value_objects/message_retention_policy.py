# domain/whatsapp/value_objects/message_retention_policy.py — SDLC-WA-011
"""Cuántos días se conservan los mensajes del canal y sus archivos de media.

Decisión del responsable (2026-11-02): 7 días, configurable; ninguna
conversación tiene obligación de conservarse.
"""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_RETENTION_DAYS = 7


@dataclass(frozen=True)
class MessageRetentionPolicy:
    message_days: int = DEFAULT_RETENTION_DAYS
    media_days: int = DEFAULT_RETENTION_DAYS

    def __post_init__(self) -> None:
        for name in ("message_days", "media_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} debe ser un entero positivo de días")
