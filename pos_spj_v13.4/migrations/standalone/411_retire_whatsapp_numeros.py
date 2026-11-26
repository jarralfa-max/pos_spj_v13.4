"""411 — retira la tabla legacy `whatsapp_numeros` (SDLC-WA-013).

El registro vivo de números de WhatsApp es `whatsapp_channel_numbers`
(decisión del responsable 2026-11-20). Ya nadie lee `whatsapp_numeros`, que
además guardaba `meta_token`/`twilio_token` en claro (SDLC-WA-008). El
responsable confirmó que no hay datos de WhatsApp en las tablas.

Si la tabla tiene filas, la migración se detiene con un mensaje y no borra
nada: esos números deben darse de alta en `whatsapp_channel_numbers` y sus
tokens en el almacén de secretos antes de reintentar.

Idempotente: sin la tabla no hace nada.

Reversa: volver a crear la tabla con el DDL de `m000_base_schema.py` (vacía) y
borrar la versión 411 de `schema_migrations`.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.411")


def run(conn) -> None:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='whatsapp_numeros'"
    ).fetchone()
    if not exists:
        return
    rows = conn.execute("SELECT COUNT(*) FROM whatsapp_numeros").fetchone()[0]
    if rows:
        raise RuntimeError(
            f"Migración 411: whatsapp_numeros tiene {rows} fila(s). No se borra nada. "
            "Dé de alta esos números en whatsapp_channel_numbers (y sus tokens en el "
            "almacén de secretos) y vacíe la tabla legacy antes de reintentar.")
    conn.execute("DROP TABLE whatsapp_numeros")
    conn.commit()
    logger.info("Migración 411: tabla legacy whatsapp_numeros retirada (estaba vacía).")
