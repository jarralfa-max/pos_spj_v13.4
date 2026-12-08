from __future__ import annotations
from decimal import Decimal
from whatsapp_service.domain.money import to_decimal
import logging
from backend.shared.ids import new_uuid

logger = logging.getLogger("wa.ai.audit")


class AIIntentAuditLog:
    """Bitácora de la resolución de intención por IA.

    SDLC-WA-011: no guarda el texto del mensaje ni un hash del teléfono (el
    sha256 sin sal de 16 hex se revertía enumerando números): sólo intención,
    confianza, origen, latencia, modelo y error. `phone_hash` y
    `message_preview` quedan NULL. Un fallo al escribir queda en el log (sin
    datos del cliente) en vez de tragarse.
    """

    def __init__(self, db):
        self.db = db

    def write(self, *, phone: str, message: str, intent: str, confidence: Decimal, source: str,
              fallback_reason: str = "", needs_clarification: bool = False, latency_ms: int = 0,
              model: str = "", error: str = ""):
        try:
            self.db.execute(
                """
                INSERT INTO ai_intent_log(id,phone_hash,message_preview,intent,confidence,source,fallback_reason,
                                          needs_clarification,latency_ms,model,error)
                VALUES(?,NULL,NULL,?,?,?,?,?,?,?,?)
                """,
                (new_uuid(), intent, to_decimal(confidence or 0), source, fallback_reason,
                 1 if needs_clarification else 0, int(latency_ms or 0), model, (error or "")[:200])
            )
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - la bitácora no debe tumbar el mensaje
            logger.warning("No se pudo escribir ai_intent_log (intent=%s, source=%s): %s",
                           intent, source, type(exc).__name__)
