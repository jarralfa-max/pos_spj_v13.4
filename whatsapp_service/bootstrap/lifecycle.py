# bootstrap/lifecycle.py — WA-4; orquesta el arranque desde SDLC-WA-016
"""
Arranque y apagado del canal.

`lifespan(app, settings)` es lo que la fábrica registra en la app. Orden
(spec SDLC-WA-016 §2):

1. Gate de secretos de producción: si falla, aborta ANTES de abrir la base.
2. Log del estado de la firma de webhooks.
3. Abre el `ERPBridge` y valida el esquema del canal (WA-007): sin esquema el
   arranque falla y no se crea nada.
4-5. `build_channel_runtime`: CompositionRoot validado y el resto del runtime.
6. Arranca los workers.
7. Al apagar, detiene los workers y LUEGO el `ExitStack` cierra el almacén y
   la conexión. Si un paso del arranque falla, el `ExitStack` cierra lo que
   ya se abrió.

`start_composition_root`/`stop_composition_root` arman sólo el
CompositionRoot sobre una ruta (sin bridge ni runtime), para herramientas y
pruebas del root; no ejecutan migraciones.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import ExitStack, asynccontextmanager
from typing import Optional

from whatsapp_service.bootstrap.channel_runtime import ChannelSettings, build_channel_runtime
from whatsapp_service.bootstrap.composition_root import WhatsAppCompositionRoot
from whatsapp_service.bootstrap.dependency_graph_validator import validate_composition_root
from whatsapp_service.bootstrap.startup_gates import (
    assert_production_secrets_configured,
    log_webhook_security_status,
)

logger = logging.getLogger("wa.main")


@asynccontextmanager
async def lifespan(app, settings: Optional[ChannelSettings] = None):
    """Startup / shutdown del microservicio."""
    logger.info("=" * 60)
    logger.info("WhatsApp Service para SPJ POS — iniciando...")

    assert_production_secrets_configured()
    log_webhook_security_status()

    settings = settings or ChannelSettings.from_environment()

    from migrations.whatsapp_runtime import validate_channel_schema
    from whatsapp_service.erp import bridge as erp_bridge

    with ExitStack() as resources:
        erp = erp_bridge.ERPBridge(settings.erp_db_path)
        resources.callback(erp.close)
        logger.info("ERP conectado: %s", settings.erp_db_path)

        # SDLC-WA-007: el esquema del canal lo crea el motor de migraciones del
        # ERP (442); el microservicio sólo valida que exista y sea compatible.
        validate_channel_schema(erp.db)

        runtime = build_channel_runtime(erp, settings, resources=resources)
        app.state.runtime = runtime
        # Sólo lectura para diagnóstico; las rutas leen `runtime`.
        app.state.erp = runtime.erp
        app.state.store = runtime.store

        runtime.workers.start()
        logger.info("WhatsApp Service listo ✅")
        logger.info("=" * 60)
        try:
            yield
        finally:
            # Los workers se detienen ANTES de que el ExitStack cierre la conexión.
            await runtime.workers.stop()


def start_composition_root(db_path: str) -> WhatsAppCompositionRoot:
    """Aplica el gate de producción, abre la conexión, construye y valida
    el CompositionRoot. El llamador es dueño del ciclo de vida de la
    conexión resultante — usar `stop_composition_root()` para cerrarla."""
    from whatsapp_service.config.settings import is_production

    if is_production():
        assert_production_secrets_configured()

    conn = sqlite3.connect(db_path, check_same_thread=False)
    root = WhatsAppCompositionRoot(conn)
    validate_composition_root(root)
    return root


def stop_composition_root(root: WhatsAppCompositionRoot) -> None:
    root.connection.close()
