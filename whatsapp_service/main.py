# main.py — WhatsApp Microservice for SPJ POS ERP
"""
FastAPI gateway — punto de entrada del microservicio.

Arrancar desde la carpeta whatsapp_service:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload

Arrancar desde la raíz del repositorio:
    uvicorn whatsapp_service.main:app --host 0.0.0.0 --port 8000 --reload

Producción:
    uvicorn main:app --host 0.0.0.0 --port 8000 --workers 2
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager, ExitStack

from fastapi import FastAPI


from whatsapp_service.config.settings import LOG_LEVEL

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
# Tokens de Meta/Twilio/Mercado Pago nunca en claro en el log (SDLC-SEC-006).
# `config.settings` (importado arriba) ya depende de `backend`.
from backend.security.audit.sensitive_data_redaction import install_redaction_filter  # noqa: E402

install_redaction_filter()
logger = logging.getLogger("wa.main")


from whatsapp_service.bootstrap.startup_gates import (  # noqa: E402
    assert_production_secrets_configured as _assert_production_secrets_configured,
    log_webhook_security_status as _log_webhook_security_status,
)


# ── Lifecycle ─────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown del microservicio."""
    logger.info("=" * 60)
    logger.info("WhatsApp Service para SPJ POS — iniciando...")

    # WA-1: aborta el arranque en producción si faltan secretos críticos,
    # ANTES de tocar migraciones/DB/routers.
    _assert_production_secrets_configured()
    _log_webhook_security_status()

    from whatsapp_service.config.settings import ERP_DB_PATH, CONTEXT_DB_PATH

    from whatsapp_service.erp.bridge import ERPBridge
    erp = ERPBridge(ERP_DB_PATH)
    with ExitStack() as resources:
        resources.callback(erp.close)
        logger.info("ERP conectado: %s", ERP_DB_PATH)

        # 1b. CompositionRoot del canal (WA-4) — reutiliza la MISMA conexión
        # `erp.db` (ya migrada arriba), no abre una segunda. Cubre hoy los 6
        # repositorios SQLite de WA-2/WA-3; el resto de §8 (Provider Gateway,
        # Webhook Processor, etc.) llega en fases posteriores — ver la tabla en
        # `bootstrap/composition_root.py`. No reemplaza nada de lo que ya se
        # construye abajo (ERPBridge/MessageRouter/flows/): coexiste en
        # paralelo, igual que el esquema WA-3 coexiste con las tablas legacy.
        from whatsapp_service.bootstrap.composition_root import WhatsAppCompositionRoot
        from whatsapp_service.bootstrap.dependency_graph_validator import validate_composition_root
        # SDLC-WA-007: el esquema del canal lo crea el motor de migraciones del
        # ERP (442); el microservicio sólo valida que exista y sea compatible.
        from migrations.whatsapp_runtime import validate_channel_schema
        validate_channel_schema(erp.db)
        composition_root = WhatsAppCompositionRoot(erp.db, erp_bridge=erp)
        validate_composition_root(composition_root)

        # 2. EventBus
        from whatsapp_service.erp.events import WAEventEmitter
        events = WAEventEmitter(erp.db)
        events.ensure_tables()

        # 3. State store
        from whatsapp_service.state.conversation import ConversationStore
        store = ConversationStore(CONTEXT_DB_PATH)
        resources.callback(store.db.close)

        # 4. Product matcher + LLM + Intent parser
        from whatsapp_service.parser.product_matcher import ProductMatcher
        from whatsapp_service.parser.llm_local import OllamaClient
        from whatsapp_service.parser.intent_parser import IntentParser
        # Sin sucursal por default (REGLA CERO): el flujo fija la sucursal real
        # (UUIDv7) por mensaje vía matcher.set_sucursal(ctx.sucursal_id).
        matcher = ProductMatcher(erp.db, sucursal_id="")
        llm = OllamaClient()
        parser = IntentParser(matcher, llm_client=llm)

        # 5. Number registry
        from whatsapp_service.config.numbers import NumberRegistry
        from whatsapp_service.messaging.sender import set_number_registry
        number_registry = NumberRegistry(erp.db)
        set_number_registry(number_registry)

        # 6. Schedules
        from whatsapp_service.config.schedules import ScheduleService
        schedules = ScheduleService(erp.db)

        # 7. Handoff
        from whatsapp_service.middleware.handoff import HandoffService
        handoff = HandoffService(erp)

        # 8. Routers
        from whatsapp_service.router.number_router import NumberRouter
        from whatsapp_service.router.message_router import MessageRouter
        number_router = NumberRouter(number_registry)
        message_router = MessageRouter(
            erp=erp, store=store, parser=parser,
            events=events, schedules=schedules, handoff=handoff)

        # 9. Inyectar en webhooks
        from whatsapp_service.webhook.whatsapp import init_webhook
        init_webhook(message_router, number_router, store)

        from whatsapp_service.webhook.mercadopago import init_mp_webhook
        init_mp_webhook(erp, events)

        # Guardar refs globales para health check
        app.state.erp = erp
        app.state.store = store
        app.state.composition_root = composition_root

        # 10. Trabajadores de fondo (SDLC-WA-006): el despachador de salida
        # reintenta los envíos fallidos mientras el servicio vive. Se detiene
        # en el `finally`, antes de que el ExitStack cierre la conexión.
        from whatsapp_service.bootstrap.channel_workers import ChannelWorkers
        workers = ChannelWorkers(composition_root)
        workers.start()
        app.state.channel_workers = workers

        logger.info("WhatsApp Service listo ✅")
        logger.info("=" * 60)

        try:
            yield
        finally:
            await workers.stop()


# ── App ───────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="SPJ POS — WhatsApp Service",
    version="1.0.0",
    description="Microservicio de WhatsApp para ERP SPJ POS v13.4",
    lifespan=lifespan,
)

# ── Registrar routers ─────────────────────────────────────────────────────────
from whatsapp_service.webhook.whatsapp import router as wa_router
from whatsapp_service.webhook.mercadopago import router as mp_router
from whatsapp_service.router.notify_router import router as notify_router
from whatsapp_service.router.notify_dispatch_router import router as notify_dispatch_router
from whatsapp_service.router.delivery_router import router as delivery_router
from whatsapp_service.router.diagnostics_router import router as diagnostics_router

app.include_router(wa_router)
app.include_router(mp_router)
app.include_router(notify_router)
# WA-18: montado ADITIVAMENTE junto al notify_router legacy (prefijo
# /api/notify/v2, sin colisión) — ver docstring de notify_dispatch_router.py.
app.include_router(notify_dispatch_router)
app.include_router(delivery_router)
# WA-20: GET /diagnostics — métricas de operación, complementa /health.
app.include_router(diagnostics_router)


# ── Health check (WA-4, §58) ────────────────────────────────────────────────
@app.get("/health")
async def health():
    """Health check real (WA-4) — database/schema/secrets hoy; los
    subsistemas que otras fases todavía no construyen (Provider Gateway,
    workers de inbox/outbox, API ERP) se reportan UNKNOWN explícitamente,
    nunca como HEALTHY falso. `service`/`erp_connected` se conservan para
    compatibilidad con `WhatsAppClient.health_check()` (ERP-side), que solo
    verifica que la respuesta no sea `None` — no depende de la forma
    exacta."""
    if not hasattr(app.state, "composition_root"):
        return {"status": "UNKNOWN", "service": "whatsapp-service", "erp_connected": False, "checks": []}

    from whatsapp_service.bootstrap.health_checks import build_health_response

    response = build_health_response(app.state.composition_root)
    response["service"] = "whatsapp-service"
    response["erp_connected"] = hasattr(app.state, "erp")
    return response


@app.get("/")
async def root():
    return {
        "service": "SPJ POS WhatsApp Service",
        "version": "1.0.0",
        "docs": "/docs",
    }
