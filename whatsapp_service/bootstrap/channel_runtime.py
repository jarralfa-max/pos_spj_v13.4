# bootstrap/channel_runtime.py — SDLC-WA-016
"""
`ChannelRuntime`: todo lo que el canal arma al arrancar, en un solo objeto
inmutable que vive en `app.state.runtime`.

Antes estas piezas se inyectaban en globals de módulo (`webhook/whatsapp.py`,
`webhook/mercadopago.py`, `messaging/sender.py`); dos apps en el mismo
proceso se pisaban. Ahora las rutas las leen de su propia app por dependencia
(`webhook/dependencies.py`) y cada app tiene su runtime.

`build_channel_runtime` contiene lo que antes vivía en `main.py::lifespan`
después de validar el esquema, en el mismo orden: CompositionRoot (y su
validación), emisor de eventos, almacén de conversación, parser, registro de
números, horarios, handoff, routers y workers.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChannelSettings:
    """Rutas de proceso que el runtime necesita. `from_environment()` las lee
    de `config/settings.py` (D4: configuración de proceso de sólo lectura) en
    el momento de arrancar, no al importar."""

    erp_db_path: str
    context_db_path: str

    @classmethod
    def from_environment(cls) -> "ChannelSettings":
        from whatsapp_service.config import settings

        return cls(erp_db_path=settings.ERP_DB_PATH, context_db_path=settings.CONTEXT_DB_PATH)


@dataclass(frozen=True)
class ChannelRuntime:
    erp: Any
    composition_root: Any
    store: Any
    events: Any
    number_registry: Any
    message_router: Any
    number_router: Any
    sender: Any
    workers: Any
    rate_limiter: Any


def build_channel_runtime(erp, settings: ChannelSettings, *, resources: ExitStack) -> ChannelRuntime:
    """Arma el runtime sobre un `ERPBridge` ya abierto y con el esquema del
    canal validado. Todo lo que abre se registra en `resources`, así un fallo
    a mitad del armado cierra lo ya abierto."""
    # CompositionRoot del canal (WA-4): reutiliza la MISMA conexión `erp.db`.
    from whatsapp_service.bootstrap.composition_root import WhatsAppCompositionRoot
    from whatsapp_service.bootstrap.dependency_graph_validator import validate_composition_root

    composition_root = WhatsAppCompositionRoot(erp.db, erp_bridge=erp)
    validate_composition_root(composition_root)

    # EventBus: sólo valida la tabla del ERP, sin DDL (SDLC-WA-007).
    from whatsapp_service.erp.events import WAEventEmitter

    events = WAEventEmitter(erp.db)
    events.validate_tables()

    # Almacén de conversación.
    from whatsapp_service.state.conversation import ConversationStore

    store = ConversationStore(settings.context_db_path)
    resources.callback(store.db.close)

    # Product matcher + LLM + intent parser. Sin sucursal por default (REGLA
    # CERO): el flujo fija la sucursal real por mensaje.
    from whatsapp_service.parser.intent_parser import IntentParser
    from whatsapp_service.parser.llm_local import OllamaClient
    from whatsapp_service.parser.product_matcher import ProductMatcher

    matcher = ProductMatcher(erp.db, sucursal_id="")
    parser = IntentParser(matcher, llm_client=OllamaClient())

    # Registro de números y el alcance con el que salen los envíos (D2 b).
    from whatsapp_service.config.numbers import NumberRegistry
    from whatsapp_service.messaging.sender import SenderScope

    number_registry = NumberRegistry(erp.db)
    sender = SenderScope(number_registry)

    from whatsapp_service.config.schedules import ScheduleService
    from whatsapp_service.middleware.handoff import HandoffService

    schedules = ScheduleService(erp.db)
    handoff = HandoffService(erp)

    from whatsapp_service.router.message_router import MessageRouter
    from whatsapp_service.router.number_router import NumberRouter

    number_router = NumberRouter(number_registry)
    message_router = MessageRouter(
        erp=erp, store=store, parser=parser,
        events=events, schedules=schedules, handoff=handoff)

    # Trabajadores de fondo (SDLC-WA-006): el despachador de salida reintenta
    # los envíos fallidos mientras el servicio vive.
    from whatsapp_service.bootstrap.channel_workers import ChannelWorkers

    # SDLC-WA-011: purga programada de mensajes (90 días por omisión) y de
    # bitácoras del canal (90 días) vencidos; decisión 2026-12-08.
    from whatsapp_service.application.message_retention_service import MessageRetentionService
    from whatsapp_service.config import settings as channel_settings

    retention = MessageRetentionService(
        conversation_db=store.db, erp_db=erp.db, events=events,
        policy=channel_settings.get_message_retention_policy)

    workers = ChannelWorkers(
        dispatcher=composition_root.outbound_dispatcher,
        inbox_worker=composition_root.inbox_worker,
        sender=sender,
        retention=retention,
    )

    # Límite de mensajes por teléfono: uno por app (ajuste 2026-12-02), así
    # dos apps del mismo proceso no comparten el conteo.
    from whatsapp_service.middleware.rate_limiter import RateLimiter

    rate_limiter = RateLimiter()

    return ChannelRuntime(
        erp=erp, composition_root=composition_root, store=store, events=events,
        number_registry=number_registry, message_router=message_router,
        number_router=number_router, sender=sender, workers=workers,
        rate_limiter=rate_limiter,
    )
