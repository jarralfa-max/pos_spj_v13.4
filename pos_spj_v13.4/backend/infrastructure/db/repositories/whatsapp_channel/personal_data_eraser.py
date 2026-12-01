"""SDLC-CRM-002 — borra los datos personales que el canal WhatsApp guarda de un
cliente anonimizado: identidad (número), contexto de sus conversaciones,
solicitudes de entrega, mensajes salientes y pedidos legacy de WhatsApp.

La identidad no se borra (los mensajes la referencian): pierde el número y queda
``BLOCKED``; si la persona vuelve a escribir, nace una identidad nueva. Un
mensaje saliente aún pendiente pasa a ``DEAD_LETTER``: no se envía nada a un
número que ya no está en el registro.
"""

from __future__ import annotations

from datetime import datetime, timezone

from backend.infrastructure.db.repositories.customer_privacy.personal_data_scrub import (
    scrub,
    select_ids,
)

PLACEHOLDER = "Cliente anonimizado"


class WhatsAppPersonalDataEraser:
    store = "whatsapp"

    def erase(self, connection, *, customer_ids: tuple[str, ...]) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        touched = 0
        identities = select_ids(connection, "whatsapp_identities", "id", "customer_id",
                                customer_ids)
        conversations = select_ids(connection, "whatsapp_conversations", "id", "identity_id",
                                   identities)
        for identity in identities:
            touched += scrub(connection, "whatsapp_identities",
                             {"wa_id": f"anonimizado:{identity}", "normalized_phone": "",
                              "identity_status": "BLOCKED", "blocked_at": now,
                              "updated_at": now}, "id", (identity,))
        touched += scrub(connection, "whatsapp_conversations",
                         {"context_json": "{}", "updated_at": now}, "id", conversations)
        touched += scrub(connection, "whatsapp_delivery_requests",
                         {"address": "Anonimizado", "customer_phone": None, "updated_at": now},
                         "conversation_id", conversations)
        pending = select_ids(connection, "whatsapp_outbox", "id", "conversation_id",
                             conversations, extra_where=" AND status='PENDING'")
        touched += scrub(connection, "whatsapp_outbox",
                         {"status": "DEAD_LETTER", "last_error": "cliente anonimizado"},
                         "id", pending)
        touched += scrub(connection, "whatsapp_outbox",
                         {"destination_phone": "", "payload_json": "{}"},
                         "conversation_id", conversations)
        touched += scrub(connection, "pedidos_whatsapp",
                         {"numero_whatsapp": "", "cliente_nombre": PLACEHOLDER,
                          "telefono_cliente": None, "direccion_entrega": None},
                         "cliente_id", customer_ids)
        return touched
