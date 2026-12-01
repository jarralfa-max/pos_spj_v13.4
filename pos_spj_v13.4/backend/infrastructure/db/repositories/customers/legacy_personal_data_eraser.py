"""SDLC-CRM-002 — borra los datos personales del registro legacy ``clientes``
del cliente anonimizado (el puente ``customers.legacy_customer_id``).

Se conserva ``rfc`` (obligación fiscal, igual que el perfil fiscal del maestro)
y los saldos/puntos legacy (no son datos personales y sostienen la historia).
"""

from __future__ import annotations

from backend.infrastructure.db.repositories.customer_privacy.personal_data_scrub import scrub

PLACEHOLDER = "Cliente anonimizado"


class LegacyCustomerPersonalDataEraser:
    store = "clientes"

    def erase(self, connection, *, customer_ids: tuple[str, ...]) -> int:
        return scrub(connection, "clientes",
                     {"nombre": PLACEHOLDER, "apellido": None, "apellido_paterno": None,
                      "telefono": None, "email": None, "direccion": None, "notas": None},
                     "id", customer_ids)
