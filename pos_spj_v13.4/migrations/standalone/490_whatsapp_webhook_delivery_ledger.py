"""490 — Registro de entregas e intentos rechazados de los webhooks (SDLC-WA-010).

1. `whatsapp_webhook_deliveries`: cada entrega aceptada del webhook de Meta o de
   Mercado Pago con el SHA-256 de su cuerpo y el id del evento del proveedor
   (`message_id` de Meta, `x-request-id` de Mercado Pago). UNIQUE por proveedor
   y hash: un cuerpo firmado capturado y reenviado no se procesa dos veces.
2. `whatsapp_webhook_rejections`: cada intento rechazado (firma inválida, sin
   secreto configurado, repetición) con motivo, IP y hash del cuerpo, nunca el
   cuerpo ni secretos; un índice por proveedor y hora para el contador de
   alertas.

Las bases nuevas las crea la 442 (`migrate_channel_schema`); ésta las agrega a
las que ya la corrieron. Sólo crea tablas e índices. Idempotente.

Reversa: borrar las dos tablas (el microservicio deja de arrancar hasta volver
a correrla: `validate_channel_schema` las exige).
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.490")


def run(conn) -> None:
    from migrations.whatsapp_runtime import create_webhook_ledger

    create_webhook_ledger(conn)
    conn.commit()
    logger.info("490: registro de entregas de webhooks del canal listo.")


up = run
