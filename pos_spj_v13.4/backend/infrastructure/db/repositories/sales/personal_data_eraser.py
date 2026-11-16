"""SDLC-CRM-002 — borra el domicilio de entrega que la venta legacy (``ventas``)
guarda del cliente anonimizado. Folio, importes, fechas y el id del cliente se
conservan: sostienen la contabilidad y la obligación fiscal. La venta canónica
(``sales``) no guarda nombre, teléfono ni domicilio.
"""

from __future__ import annotations

from backend.infrastructure.db.repositories.customer_privacy.personal_data_scrub import scrub


class SalesPersonalDataEraser:
    store = "ventas"

    def erase(self, connection, *, customer_ids: tuple[str, ...]) -> int:
        return scrub(connection, "ventas", {"direccion_entrega": None}, "cliente_id",
                     customer_ids)
