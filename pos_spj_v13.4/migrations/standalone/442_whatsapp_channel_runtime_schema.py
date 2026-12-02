"""442 — El esquema del canal WhatsApp lo crea el motor del ERP (SDLC-WA-007).

Antes el microservicio corría `migrate_channel_schema` sobre la base del ERP en
cada arranque (DDL desde un servicio externo). `wa_horarios_sucursal`,
`ai_intent_log`, `wa_business_idempotency` y la marca de versión
`whatsapp_runtime_schema` sólo nacían así. Ahora los crea esta migración (con el
mismo código y las mismas validaciones de identidad TEXT) y el microservicio sólo
los valida (`validate_channel_schema`). Idempotente; no convierte datos.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.442")


def run(conn) -> None:
    from migrations.whatsapp_runtime import migrate_channel_schema

    migrate_channel_schema(conn)
    logger.info("442: esquema del canal WhatsApp listo.")


up = run
