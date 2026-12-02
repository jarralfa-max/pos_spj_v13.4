# bootstrap/application_factory.py — WA-4; entrypoint real desde SDLC-WA-016
"""
`WhatsAppApplicationFactory(settings=None).create()` arma la app completa del
microservicio: lifespan (`bootstrap/lifecycle.py`), routers, `/health` y `/`.
`main.py` sólo configura el logging y hace `app = create_app()`.

Cada app tiene su propio runtime en `app.state.runtime`: dos apps en el mismo
proceso (p. ej. en pruebas) no comparten nada. Con `settings=None` las rutas
de la base se leen del entorno (`config/settings.py`) al arrancar.
"""
from __future__ import annotations

from functools import partial
from typing import Optional

from fastapi import FastAPI, Request

from whatsapp_service.bootstrap.channel_runtime import ChannelSettings
from whatsapp_service.bootstrap.lifecycle import lifespan
from whatsapp_service.webhook.dependencies import RuntimeUnavailable, runtime_unavailable_handler


def channel_routers():
    """Routers montados, cada uno con su motivo (D1 a: sin flag)."""
    from whatsapp_service.router.delivery_router import router as delivery_router
    from whatsapp_service.router.diagnostics_router import router as diagnostics_router
    from whatsapp_service.router.notify_dispatch_router import router as notify_dispatch_router
    from whatsapp_service.router.notify_router import router as notify_router
    from whatsapp_service.webhook.mercadopago import router as mp_router
    from whatsapp_service.webhook.whatsapp import router as wa_router

    return [
        # Webhook legacy de Meta (flows/): es el vivo hasta su corte al
        # pipeline canónico en SDLC-WA-019.
        wa_router,
        # Confirmación de pagos de Mercado Pago.
        mp_router,
        # /api/notify/* legacy: lo llama hoy el ERP
        # (backend/infrastructure/integrations/whatsapp_client.py); su retiro
        # va con SDLC-WA-019.
        notify_router,
        # WA-18: /api/notify/v2, en paralelo al legacy, sin colisión de prefijo.
        notify_dispatch_router,
        # Pedidos WhatsApp que consulta Delivery del ERP.
        delivery_router,
        # WA-20: GET /diagnostics — métricas de operación, complementa /health.
        diagnostics_router,
    ]


class WhatsAppApplicationFactory:
    def __init__(self, settings: Optional[ChannelSettings] = None) -> None:
        self._settings = settings

    def create(self) -> FastAPI:
        app = FastAPI(
            title="SPJ POS — WhatsApp Service",
            version="1.0.0",
            description="Microservicio de WhatsApp para ERP SPJ POS v13.4",
            lifespan=partial(lifespan, settings=self._settings),
        )
        app.add_exception_handler(RuntimeUnavailable, runtime_unavailable_handler)
        for router in channel_routers():
            app.include_router(router)

        @app.get("/health")
        async def health(request: Request):
            """Health check real (WA-4): database/schema/secrets; lo que todavía
            no existe se reporta UNKNOWN, nunca HEALTHY falso. `service` y
            `erp_connected` se conservan para `WhatsAppClient.health_check()`."""
            runtime = getattr(request.app.state, "runtime", None)
            if runtime is None:
                return {"status": "UNKNOWN", "service": "whatsapp-service",
                        "erp_connected": False, "checks": []}

            from whatsapp_service.bootstrap.health_checks import build_health_response

            response = build_health_response(runtime.composition_root)
            response["service"] = "whatsapp-service"
            response["erp_connected"] = runtime.erp is not None
            return response

        @app.get("/")
        async def root():
            return {
                "service": "SPJ POS WhatsApp Service",
                "version": "1.0.0",
                "docs": "/docs",
            }

        return app


def create_app(settings: Optional[ChannelSettings] = None) -> FastAPI:
    """Atajo: la app con la configuración del entorno."""
    return WhatsAppApplicationFactory(settings).create()
