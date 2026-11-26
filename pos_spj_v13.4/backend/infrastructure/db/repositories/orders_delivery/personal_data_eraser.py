"""SDLC-CRM-002 — borra el domicilio de entrega de los pedidos del cliente
anonimizado (``order_addresses``; ``customer_orders.delivery_address_id`` apunta
ahí). Decisión del responsable 2026-11-19: «solo direcciones» — nombre y
teléfono de contacto del pedido, importes, estados y folios se conservan.

Se conservan código postal, municipio y estado (misma regla que los domicilios
del maestro, auditoría CRM F15: no identifican a la persona).
"""

from __future__ import annotations

from backend.infrastructure.db.repositories.customer_privacy.personal_data_scrub import (
    scrub,
    select_ids,
)


class CustomerOrderAddressEraser:
    store = "order_addresses"

    def erase(self, connection, *, customer_ids: tuple[str, ...]) -> int:
        orders = select_ids(connection, "customer_orders", "id", "customer_id", customer_ids)
        return scrub(connection, "order_addresses",
                     {"street": "Anonimizado", "exterior_number": "", "interior_number": None,
                      "neighborhood": None, "references": None, "latitude": None,
                      "longitude": None},
                     "order_id", orders)
