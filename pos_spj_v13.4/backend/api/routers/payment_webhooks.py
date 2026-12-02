"""Webhook central de Mercado Pago (SDLC-PAY-010, ADR-MP-002).

`POST /api/v1/payments/webhooks/mercadopago`. Es la ÚNICA ruta que el túnel
ngrok debe exponer para pagos. El router no decide nada: lee el cuerpo con
límite de tamaño y delega en `app.state.payment_webhook_receiver`
(`backend.application.payments.webhooks.PaymentWebhookReceiver`), que
verifica la firma y guarda la notificación antes de responder 200. Sin
receptor configurado responde 503 (el proveedor reintenta).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, status

from backend.application.payments.webhooks import MAX_BODY_BYTES, WebhookRejected

logger = logging.getLogger("spj.api.payment_webhooks")
router = APIRouter(prefix="/v1/payments/webhooks", tags=["payments"])

__all__ = ["router", "MAX_BODY_BYTES"]


@router.post("/mercadopago")
async def mercadopago_webhook(request: Request) -> dict:
    receptor = getattr(request.app.state, "payment_webhook_receiver", None)
    if receptor is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Webhook de pagos no configurado")
    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            "Notificación demasiado grande")
    cuerpo = await request.body()
    try:
        return receptor.receive(headers=dict(request.headers),
                                query=dict(request.query_params), body=cuerpo)
    except WebhookRejected as exc:
        logger.warning("Webhook de pagos rechazado (%s): %s", exc.http_status, exc)
        raise HTTPException(exc.http_status, str(exc)) from None
