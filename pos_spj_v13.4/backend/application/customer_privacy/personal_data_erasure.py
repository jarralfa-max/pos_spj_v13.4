"""SDLC-CRM-002 — puerto de borrado de datos personales fuera del maestro.

La anonimización (``AnonymizeCustomerUseCase``) ya no se queda en el maestro de
clientes: llama, en la MISMA transacción, a un borrador por almacén. Cada
borrador vive en el paquete de repositorios de su contexto y sólo hace
``UPDATE`` parametrizado; ninguno borra filas, para que la operación y la
contabilidad conserven su historia.

``RETAINED`` documenta lo que se conserva a propósito y por qué (objetivo del
ítem: "alcanza cada almacén... o documenta por qué uno se conserva"). Decisión
del responsable (2026-11-02): se conservan "los requeridos según sea el caso" por
obligación fiscal.
"""

from __future__ import annotations

from typing import Protocol


class PersonalDataEraser(Protocol):
    store: str

    def erase(self, connection, *, customer_ids: tuple[str, ...]) -> int: ...


#: Lo que la anonimización conserva, con su motivo.
RETAINED: tuple[tuple[str, str], ...] = (
    ("customer_tax_profiles, customers.legal_name, clientes.rfc",
     "RFC y razón social: obligación fiscal (facturas emitidas)"),
    ("customer_addresses FISCAL/BILLING",
     "domicilio fiscal de facturas emitidas: obligación fiscal"),
    ("sale_invoice_requests",
     "datos del receptor de una factura solicitada: obligación fiscal"),
    ("sales, ventas, receivables, journal_lines",
     "folio, importes, fechas e id del cliente: contabilidad y CxC (sin nombre ni teléfono)"),
    ("delivery_orders, delivery_cut_items",
     "pipeline legacy de repartos congelado por SDLC-ORD-003 (no admite código nuevo): "
     "pendiente de su retiro"),
    ("crm_notes, crm_activities y notas libres de pedidos/ventas",
     "texto libre: no se puede depurar sin revisión humana; pendiente"),
    ("whatsapp_messages",
     "sólo metadatos y una referencia (payload_reference) al contenido, que no vive en la "
     "base del ERP"),
    ("whatsapp_queue, wa_reminder_queue, wa_event_log",
     "colas del servicio WhatsApp legacy, por número y sin id de cliente: pendiente de "
     "decisión"),
    ("customer_orders (contacto), leads, cotizaciones, crm_notes, colas legacy de WhatsApp",
     "decisión del responsable 2026-11-19: «solo direcciones»; se conservan"),
)


def default_erasers() -> tuple[PersonalDataEraser, ...]:
    from backend.infrastructure.db.repositories.customers.legacy_personal_data_eraser import (
        LegacyCustomerPersonalDataEraser,
    )
    from backend.infrastructure.db.repositories.orders_delivery.personal_data_eraser import (
        CustomerOrderAddressEraser,
    )
    from backend.infrastructure.db.repositories.sales.personal_data_eraser import (
        SalesPersonalDataEraser,
    )
    from backend.infrastructure.db.repositories.whatsapp_channel.personal_data_eraser import (
        WhatsAppPersonalDataEraser,
    )
    return (LegacyCustomerPersonalDataEraser(), WhatsAppPersonalDataEraser(),
            SalesPersonalDataEraser(), CustomerOrderAddressEraser())
