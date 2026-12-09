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
from fastapi import APIRouter, Depends, Request, Query, Response

from whatsapp_service.bootstrap.channel_runtime import ChannelRuntime
from whatsapp_service.bootstrap.webhook_authenticator import SIGNATURE_HEADER, WebhookAuthenticator
from whatsapp_service.models.message import IncomingMessage
from whatsapp_service.middleware.rate_limiter import RateLimiter
from whatsapp_service.webhook.dependencies import bind_sender, get_runtime
from whatsapp_service.infrastructure.webhooks.delivery_ledger import (
    META, REASON_INVALID_SIGNATURE, REASON_REPLAY, REASON_UNSIGNED, meta_event_id,
)

from whatsapp_service.infrastructure.security.redaction import redact_phone
logger = logging.getLogger("wa.webhook")
router = APIRouter()

# SDLC-WA-016: el router de mensajes, el de números, el almacén y el
# limitador por teléfono ya no viven en el módulo; cada solicitud los lee del
# runtime de su app (`Depends(get_runtime)`).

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
async def receive_message(request: Request,
                          runtime: ChannelRuntime = Depends(get_runtime),
                          _sender=Depends(bind_sender)):
    """Recibe mensajes entrantes de WhatsApp."""
    body = await request.body()

    # SDLC-WA-016: la firma la verifica el `WebhookAuthenticator` del root
    # (403 firma mala/ausente, 503 sin secreto salvo el opt-in de desarrollo).
    client_host = request.client.host if request.client else "?"
    ledger = _ledger(runtime)
    rejected = _authenticator(runtime).rejection_status(
        body, request.headers.get(SIGNATURE_HEADER, ""), client_host)
    if rejected is not None:
        # SDLC-WA-010: el intento queda consultable, no sólo en el log.
        if ledger is not None:
            ledger.record_rejection(
                META, REASON_INVALID_SIGNATURE if rejected == 403 else REASON_UNSIGNED,
                body=body, client_host=client_host)
        return Response(status_code=rejected)

    # Nota (WA-1): a diferencia de MercadoPago, el esquema
    # X-Hub-Signature-256 de Meta no incluye un timestamp firmado, así que no
    # hay forma sólida de acotar una ventana de replay a nivel de firma aquí.
    # SDLC-WA-010: la defensa contra el reenvío es el registro de entregas
    # (hash del cuerpo, único por proveedor), además del dedupe por message_id.
    try:
        data = loads_decimal(body)
    except Exception:
        return {"status": "error", "detail": "invalid json"}

    delivery_id = None
    if ledger is not None:
        event_id = meta_event_id(data)
        delivery_id = ledger.claim(META, body, event_id)
        if delivery_id is None:
            logger.warning("Entrega repetida del webhook de Meta desde %s; no se procesa", client_host)
            ledger.record_rejection(META, REASON_REPLAY, body=body, client_host=client_host,
                                    provider_event_id=event_id)
            return {"status": "duplicate"}

    # Ignorar status updates (read receipts, etc.)
    if RateLimiter.is_status_update(data):
        return {"status": "ok"}

    # Ignorar mensajes de grupos
    if RateLimiter.is_group_message(data):
        return {"status": "ok"}

    # SDLC-WA-006: se procesan TODOS los mensajes del lote, no sólo el primero.
    failed = False
    for msg in IncomingMessage.from_webhook_batch(data):
        if not await _process_incoming(msg, runtime):
            failed = True

    if failed:
        # Ya no se responde 200 ante una falla: Meta reentrega el POST y los
        # mensajes que sí se procesaron se descartan por su marca de visto.
        # SDLC-WA-010: se suelta el reclamo de la entrega para que la
        # reentrega no se tome por repetición.
        if ledger is not None:
            ledger.release(delivery_id)
        return Response(status_code=500)
    return {"status": "ok"}


def _ledger(runtime: ChannelRuntime):
    """El registro de entregas del CompositionRoot; una app sin root (un
    router suelto en una prueba) no registra entregas."""
    root = runtime.composition_root
    return root.webhook_delivery_ledger if root is not None else None


def _authenticator(runtime: ChannelRuntime) -> WebhookAuthenticator:
    """El del CompositionRoot; una app sin root (un router suelto en una
    prueba) usa el mismo autenticador con la configuración del proceso."""
    root = runtime.composition_root
    if root is not None:
        return root.webhook_authenticator
    return WebhookAuthenticator.from_settings()


async def _process_incoming(msg: IncomingMessage, runtime: ChannelRuntime) -> bool:
    """Procesa un mensaje. Devuelve False si falló y debe reentregarse."""
    store = runtime.store
    number_router = runtime.number_router
    message_router = runtime.message_router
    # Idempotencia: no procesar duplicados
    if store and store.is_duplicate(msg.message_id):
        logger.debug("Duplicado ignorado: %s", msg.message_id)
        return True

    # Rate limiting: el limitador es del runtime de esta app (ajuste 2026-12-02).
    rate_limiter = runtime.rate_limiter
    if rate_limiter is not None and not rate_limiter.is_allowed(msg.from_number):
        logger.warning("Rate limited: %s", redact_phone(msg.from_number))
        return True

    # Registrar mensaje: el INSERT con message_id UNIQUE es el reclamo. Si otro
    # proceso lo ganó entre la consulta de arriba y aquí, no se procesa dos veces.
    if store:
        claimed = store.log_message(
            msg.message_id, msg.from_number, "in",
            msg.text or msg.interactive_id or msg.type.value)
        if claimed is False:
            logger.debug("Duplicado concurrente ignorado: %s", msg.message_id)
            return True

    try:
        # Routing por número
        numero_cfg = number_router.route(msg) if number_router else None

        # Procesar mensaje
        if message_router and numero_cfg:
            await message_router.route(msg, numero_cfg)
    except Exception as e:
        logger.error("Error procesando mensaje de %s: %s; queda para reentrega",
                     redact_phone(msg.from_number), e, exc_info=True)
        if store and hasattr(store, "forget_message"):
            store.forget_message(msg.message_id)
        return False
    return True
