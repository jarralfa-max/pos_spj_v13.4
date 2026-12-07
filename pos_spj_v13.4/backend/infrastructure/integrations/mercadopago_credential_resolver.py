"""Fuente ÚNICA del Access Token de Mercado Pago en el backend (SDLC-PAY-022).

Antes este módulo era huérfano: creaba en silencio la definición y la
instancia la primera vez, y ante cualquier error devolvía el nombre de
secreto fijo ``mp_access_token`` para no "bloquear un enlace de pago" del
servicio legacy, que ya no existe. Esa tolerancia escondía justo lo que
importa en pagos: qué cuenta y qué ambiente cobran.

Ahora resuelve, SIN escribir nada:

- la definición ``MERCADOPAGO`` activa;
- la ÚNICA instancia activa del ambiente pedido (SANDBOX o PRODUCTION;
  decisión del responsable 2026-11-02: ambos en la misma pantalla);
- su referencia ``mp_access_token`` y el secreto detrás, en el almacén
  protegido de la máquina (PAY-001: temporalmente, en cada caja).

Cualquier hueco es un error explícito (``MissingCredentialError``): nunca se
cobra con un token adivinado. El token no se registra en logs.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.domain.integrations.entities.integration_instance import (
    ENVIRONMENT_PRODUCTION,
    ENVIRONMENTS,
)
from backend.domain.integrations.exceptions import (
    IntegrationsInvalidValueError,
    MissingCredentialError,
)
from backend.infrastructure.db.repositories.integrations.integration_definition_repository import (
    SqliteIntegrationDefinitionRepository,
)
from backend.infrastructure.db.repositories.integrations.integration_instance_repository import (
    SqliteIntegrationInstanceRepository,
)

DEFINITION_CODE = "MERCADOPAGO"
CREDENTIAL_NAME = "mp_access_token"


@dataclass(frozen=True, slots=True)
class MercadoPagoCredential:
    access_token: str
    environment: str
    instance_id: str
    #: Cuenta cobradora esperada (``config["account_id"]``), si se declaró.
    account_id: str | None = None

    def __repr__(self) -> str:  # el token nunca se imprime
        return (f"MercadoPagoCredential(environment={self.environment!r}, "
                f"instance_id={self.instance_id!r}, account_id={self.account_id!r})")


def resolve_mercadopago_credential(connection, secret_store, *,
                                   environment: str = ENVIRONMENT_PRODUCTION
                                   ) -> MercadoPagoCredential:
    environment = str(environment or "").strip().upper()
    if environment not in ENVIRONMENTS:
        raise IntegrationsInvalidValueError(f"Ambiente inválido {environment!r}")
    definition = SqliteIntegrationDefinitionRepository(connection).get_by_code(DEFINITION_CODE)
    if definition is None or not definition.active:
        raise MissingCredentialError(
            "Mercado Pago no está dado de alta en Configuración → Integraciones")
    instances = [
        i for i in SqliteIntegrationInstanceRepository(connection).list_by_definition(definition.id)
        if i.active and i.environment == environment
    ]
    if len(instances) != 1:
        raise MissingCredentialError(
            f"Se necesita exactamente una instancia activa de Mercado Pago en {environment}; "
            f"hay {len(instances)}")
    instance = instances[0]
    secret_name = instance.credential_references.get(CREDENTIAL_NAME)
    if not secret_name:
        raise MissingCredentialError(
            f"La instancia «{instance.name}» no tiene la credencial «{CREDENTIAL_NAME}»")
    token = (secret_store.get_secret(secret_name) or "").strip()
    if not token:
        raise MissingCredentialError(
            f"La credencial de «{instance.name}» está vacía o fue revocada")
    account = str((instance.config or {}).get("account_id") or "").strip() or None
    return MercadoPagoCredential(token, environment, instance.id, account)
