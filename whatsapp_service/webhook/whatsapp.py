# webhook/whatsapp.py — Webhook oficial de WhatsApp Cloud API
"""
GET  /webhook → Verificación de Meta
POST /webhook → Recepción de mensajes
"""
from __future__ import annotations
from whatsapp_service.domain.money import loads_decimal
import json
import logging
import hmac
from fastapi import APIRouter, Request, Query, Response

from whatsapp_service.middleware.hmac_validator import verify_signature
from whatsapp_service.models.message import IncomingMessage
from whatsapp_service.middleware.rate_limiter import RateLimiter

logger = logging.getLogger("wa.webhook")
router = APIRouter()

# Estas se inyectan desde main.py al arrancar
_message_router = None
_number_router = None
_conversation_store = None
_rate_limiter = RateLimiter()


def init_webhook(message_router, number_router, conversation_store):
    global _message_router, _number_router, _conversation_store
    _message_router = message_router
    _number_router = number_router
    _conversation_store = conversation_store

@router.get("/webhook")
async def verify_webhook(
    mode: str = Query(None, alias="hub.mode"),
    token: str = Query(None, alias="hub.verify_token"),
    challenge: str = Query(None, alias="hub.challenge"),
):
    """
    Verificación del webhook por Meta.

    El verify token se lee primero desde la configuración guardada por el
    módulo WhatsApp en configuraciones.wa_verify_token y después desde .env
    como respaldo.
    """
    from whatsapp_service.config.settings import get_verify_token

    verify_token = get_verify_token()

    if not verify_token:
        logger.error("Verify token no configurado; verificación rechazada.")
        return Response(status_code=503)

    token_ok = bool(token) and hmac.compare_digest(str(token), str(verify_token))

    if mode == "subscribe" and token_ok:
        logger.info("Webhook verificado exitosamente")
        return Response(content=challenge, media_type="text/plain")

    logger.warning("Verificación fallida: verify token inválido.")
    return Response(status_code=403)

@router.post("/webhook")
async def receive_message(request: Request):
    """Recibe mensajes entrantes de WhatsApp."""
    from whatsapp_service.config.settings import (
        allow_unsigned_webhooks,
        get_app_secret,
        unsigned_webhook_rejection,
    )
    body = await request.body()

    app_secret = get_app_secret()
    if app_secret:
        sig_header = request.headers.get("X-Hub-Signature-256", "")
        if not verify_signature(body, sig_header, app_secret):
            logger.warning("Firma HMAC inválida desde %s", request.client.host)
            return Response(status_code=403)
    elif allow_unsigned_webhooks():
        logger.warning(
            "WA_APP_SECRET no configurado; verificación de firma omitida por "
            "WA_ALLOW_UNSIGNED_WEBHOOKS (sólo máquina de desarrollo)."
        )
    else:
        # WA-1 / S4, SDLC-WA-002: sin WA_APP_SECRET no hay forma de verificar
        # que el mensaje viene realmente de Meta. Fail-closed en cualquier
        # entorno salvo el opt-in explícito de arriba.
        logger.error(unsigned_webhook_rejection("WA_APP_SECRET"))
        return Response(status_code=503)

    # Nota (WA-1): a diferencia de MercadoPago, el esquema
    # X-Hub-Signature-256 de Meta no incluye un timestamp firmado, así que no
    # hay forma sólida de acotar una ventana de replay a nivel de firma aquí.
    # La mitigación real contra reprocesamiento es el dedupe por message_id
    # de abajo (`_process_incoming`).
    try:
        data = loads_decimal(body)
    except Exception:
        return {"status": "error", "detail": "invalid json"}

    # Ignorar status updates (read receipts, etc.)
    if RateLimiter.is_status_update(data):
        return {"status": "ok"}

    # Ignorar mensajes de grupos
    if RateLimiter.is_group_message(data):
        return {"status": "ok"}

    # SDLC-WA-006: se procesan TODOS los mensajes del lote, no sólo el primero.
    failed = False
    for msg in IncomingMessage.from_webhook_batch(data):
        if not await _process_incoming(msg):
            failed = True

    if failed:
        # Ya no se responde 200 ante una falla: Meta reentrega el POST y los
        # mensajes que sí se procesaron se descartan por su marca de visto.
        return Response(status_code=500)
    return {"status": "ok"}


async def _process_incoming(msg: IncomingMessage) -> bool:
    """Procesa un mensaje. Devuelve False si falló y debe reentregarse."""
    # Idempotencia: no procesar duplicados
    if _conversation_store and _conversation_store.is_duplicate(msg.message_id):
        logger.debug("Duplicado ignorado: %s", msg.message_id)
        return True

    # Rate limiting
    if not _rate_limiter.is_allowed(msg.from_number):
        logger.warning("Rate limited: %s", msg.from_number)
        return True

    # Registrar mensaje: el INSERT con message_id UNIQUE es el reclamo. Si otro
    # proceso lo ganó entre la consulta de arriba y aquí, no se procesa dos veces.
    if _conversation_store:
        claimed = _conversation_store.log_message(
            msg.message_id, msg.from_number, "in",
            msg.text or msg.interactive_id or msg.type.value)
        if claimed is False:
            logger.debug("Duplicado concurrente ignorado: %s", msg.message_id)
            return True

    try:
        # Routing por número
        numero_cfg = _number_router.route(msg) if _number_router else None

        # Procesar mensaje
        if _message_router and numero_cfg:
            await _message_router.route(msg, numero_cfg)
    except Exception as e:
        logger.error("Error procesando mensaje de %s: %s; queda para reentrega",
                     msg.from_number, e, exc_info=True)
        if _conversation_store and hasattr(_conversation_store, "forget_message"):
            _conversation_store.forget_message(msg.message_id)
        return False
    return True
