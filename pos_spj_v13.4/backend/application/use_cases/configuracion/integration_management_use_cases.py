"""Use cases for the "Integraciones" section (Definitions/Instances/
Credentials/Health/Webhooks) — SET-19 cutover. Same shape as
`document_template_use_cases.py`/`customer_display_advertising_use_cases.py`:
thin orchestration over `backend/domain/integrations/` (SET-19),
construct/mutate the entity, persist.

`SetIntegrationInstanceCredentialUseCase` is the ONLY place in this file
that touches `SecretStoreGateway`, and only ever calls `set_secret()` —
never `get_secret()`. `SecretStoreGateway`'s own docstring is explicit
that UI-reachable code must never read a raw secret back; this use case
writes a value (when given) and always records the reference, mirroring
`PaymentProviderSettingsService.save_mercado_pago_settings()`'s own
"blank means don't touch the stored secret" contract.
"""

from __future__ import annotations

from enum import Enum

from backend.domain.integrations.entities.integration_definition import IntegrationDefinition
from backend.domain.integrations.entities.integration_health_check import IntegrationHealthCheck
from backend.domain.integrations.entities.integration_instance import IntegrationInstance
from backend.domain.integrations.entities.webhook_endpoint import WebhookEndpoint
from backend.domain.integrations.enums import IntegrationCategory, WebhookSignatureScheme
from backend.domain.integrations.exceptions import (
    IntegrationDefinitionNotFoundError,
    IntegrationInstanceNotFoundError,
    IntegrationsInvalidValueError,
    MissingCredentialError,
    WebhookEndpointNotFoundError,
)
from backend.infrastructure.db.repositories.integrations.integration_definition_repository import (
    SqliteIntegrationDefinitionRepository,
)
from backend.infrastructure.db.repositories.integrations.integration_health_check_repository import (
    SqliteIntegrationHealthCheckRepository,
)
from backend.infrastructure.db.repositories.integrations.integration_instance_repository import (
    SqliteIntegrationInstanceRepository,
)
from backend.infrastructure.db.repositories.integrations.webhook_endpoint_repository import (
    SqliteWebhookEndpointRepository,
)
from backend.application.configuracion.authorization import ConfiguracionActionAuthorizer
from backend.application.configuracion.permissions import ConfiguracionPermissions
from backend.application.security.unwired_policy import unwired


class IntegrationDefinitionStatusAction(str, Enum):
    ACTIVATE = "ACTIVATE"
    DEACTIVATE = "DEACTIVATE"


class IntegrationInstanceStatusAction(str, Enum):
    ACTIVATE = "ACTIVATE"
    DEACTIVATE = "DEACTIVATE"


#: Permiso por acción. ÚNICA fuente: la verifica el caso de uso
#: (SDLC-ARQ-PERM-001) y el presentador la importa para su mensaje previo.
INTEGRATION_DEFINITION_STATUS_PERMISSIONS = {
    IntegrationDefinitionStatusAction.ACTIVATE: ConfiguracionPermissions.INTEGRACIONES_ACTIVAR,
    IntegrationDefinitionStatusAction.DEACTIVATE: ConfiguracionPermissions.INTEGRACIONES_DESACTIVAR,
}
INTEGRATION_INSTANCE_STATUS_PERMISSIONS = {
    IntegrationInstanceStatusAction.ACTIVATE: ConfiguracionPermissions.INTEGRACIONES_ACTIVAR,
    IntegrationInstanceStatusAction.DEACTIVATE: ConfiguracionPermissions.INTEGRACIONES_DESACTIVAR,
}


class WebhookEndpointStatusAction(str, Enum):
    ACTIVATE = "ACTIVATE"
    DEACTIVATE = "DEACTIVATE"


# ── IntegrationDefinition ────────────────────────────────────────────────────

class CreateIntegrationDefinitionUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._definitions = SqliteIntegrationDefinitionRepository(connection)

    def execute(
        self, *, code: str, name: str, category: IntegrationCategory | str,
        required_credential_names: tuple[str, ...] | list[str] = (),
    ) -> IntegrationDefinition:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_CREAR)
        definition = IntegrationDefinition.create(
            code=code, name=name, category=IntegrationCategory(category),
            required_credential_names=required_credential_names,
        )
        self._definitions.save(definition)
        self._conn.commit()
        return definition


class UpdateIntegrationDefinitionUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._definitions = SqliteIntegrationDefinitionRepository(connection)

    def execute(
        self, *, definition_id: str, name: str, required_credential_names: tuple[str, ...] | list[str] = (),
    ) -> IntegrationDefinition:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_EDITAR)
        definition = self._definitions.get(definition_id)
        if definition is None:
            raise IntegrationDefinitionNotFoundError(f"Definición {definition_id} no encontrada")
        definition.update_details(name=name, required_credential_names=required_credential_names)
        self._definitions.save(definition)
        self._conn.commit()
        return definition


class ChangeIntegrationDefinitionStatusUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._definitions = SqliteIntegrationDefinitionRepository(connection)

    def execute(self, *, definition_id: str, action: IntegrationDefinitionStatusAction) -> IntegrationDefinition:
        self._authz.require_mapped(INTEGRATION_DEFINITION_STATUS_PERMISSIONS, action)
        definition = self._definitions.get(definition_id)
        if definition is None:
            raise IntegrationDefinitionNotFoundError(f"Definición {definition_id} no encontrada")

        if action is IntegrationDefinitionStatusAction.ACTIVATE:
            definition.activate()
        elif action is IntegrationDefinitionStatusAction.DEACTIVATE:
            definition.deactivate()

        self._definitions.save(definition)
        self._conn.commit()
        return definition


# ── IntegrationInstance ──────────────────────────────────────────────────────

class CreateIntegrationInstanceUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._instances = SqliteIntegrationInstanceRepository(connection)

    def execute(self, *, definition_id: str, name: str, config: dict | None = None) -> IntegrationInstance:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_CREAR)
        instance = IntegrationInstance.create(definition_id=definition_id, name=name, config=config)
        self._instances.save(instance)
        self._conn.commit()
        return instance


class UpdateIntegrationInstanceUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._instances = SqliteIntegrationInstanceRepository(connection)

    def execute(self, *, instance_id: str, name: str, config: dict | None = None) -> IntegrationInstance:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_EDITAR)
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")
        instance.update_details(name=name, config=config)
        self._instances.save(instance)
        self._conn.commit()
        return instance


class ChangeIntegrationInstanceStatusUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._instances = SqliteIntegrationInstanceRepository(connection)

    def execute(self, *, instance_id: str, action: IntegrationInstanceStatusAction) -> IntegrationInstance:
        self._authz.require_mapped(INTEGRATION_INSTANCE_STATUS_PERMISSIONS, action)
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")

        if action is IntegrationInstanceStatusAction.ACTIVATE:
            instance.activate()
        elif action is IntegrationInstanceStatusAction.DEACTIVATE:
            instance.deactivate()

        self._instances.save(instance)
        self._conn.commit()
        return instance


class SetIntegrationInstanceCredentialUseCase:
    def __init__(self, connection, secret_store, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._instances = SqliteIntegrationInstanceRepository(connection)
        self._secret_store = secret_store

    def execute(
        self, *, instance_id: str, credential_name: str, secret_name: str, secret_value: str | None = None,
    ) -> IntegrationInstance:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_SECRETOS)
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")
        if secret_value:
            self._secret_store.set_secret(secret_name, secret_value)
        instance.set_credential_reference(credential_name, secret_name)
        self._instances.save(instance)
        self._conn.commit()
        return instance


def _audit_credential(conn, action: str, instance: IntegrationInstance, credential_name: str,
                      actor: str, **extra) -> None:
    """Rastro de credenciales (SDLC-PAY-022): quién, cuál y en qué ambiente.
    Nunca el valor del secreto."""
    from backend.infrastructure.db.repositories.settings.audit_log_repository import (
        SqliteAuditLogRepository,
    )
    SqliteAuditLogRepository(conn).record(
        action=action, entity="integration_instance", entity_id=instance.id, actor=actor,
        after={"credential": credential_name, "environment": instance.environment, **extra})


def _require_reference(instance: IntegrationInstance, credential_name: str) -> str:
    secret_name = instance.credential_references.get(credential_name)
    if not secret_name:
        raise MissingCredentialError(
            f"La instancia no tiene referencia a la credencial «{credential_name}».")
    return secret_name


class ChangeIntegrationEnvironmentUseCase:
    """Cambia SANDBOX <-> PRODUCTION (SDLC-PAY-022). Decisión del responsable
    (2026-11-02): sólo Sistemas, con el permiso de secretos. Un cambio de
    ambiente invalida la última prueba: hay que volver a probar la conexión."""

    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._instances = SqliteIntegrationInstanceRepository(connection)
        self._checks = SqliteIntegrationHealthCheckRepository(connection)

    def execute(self, *, instance_id: str, environment: str) -> IntegrationInstance:
        actor = self._authz.require(ConfiguracionPermissions.INTEGRACIONES_SECRETOS)
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")
        before = instance.environment
        instance.set_environment(environment)
        if instance.environment == before:
            return instance
        self._instances.save(instance)
        self._checks.save(IntegrationHealthCheck.record(
            instance_id=instance.id, success=False,
            message=f"Ambiente cambiado de {before} a {instance.environment}: falta probar"))
        from backend.infrastructure.db.repositories.settings.audit_log_repository import (
            SqliteAuditLogRepository,
        )
        SqliteAuditLogRepository(self._conn).record(
            action="AMBIENTE_CAMBIADO", entity="integration_instance", entity_id=instance.id,
            actor=actor, before={"environment": before},
            after={"environment": instance.environment})
        self._conn.commit()
        return instance


class RotateIntegrationCredentialUseCase:
    """Rota el secreto de una credencial (SDLC-PAY-022): reemplaza el valor,
    deja rastro y marca la instancia como no verificada hasta probarla."""

    def __init__(self, connection, secret_store, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._secret_store = secret_store
        self._instances = SqliteIntegrationInstanceRepository(connection)
        self._checks = SqliteIntegrationHealthCheckRepository(connection)

    def execute(self, *, instance_id: str, credential_name: str, new_value: str) -> IntegrationInstance:
        actor = self._authz.require(ConfiguracionPermissions.INTEGRACIONES_SECRETOS)
        if not str(new_value or "").strip():
            raise IntegrationsInvalidValueError("La credencial nueva no puede estar vacía")
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")
        secret_name = _require_reference(instance, credential_name)
        self._secret_store.rotate_secret(secret_name, str(new_value).strip())
        self._checks.save(IntegrationHealthCheck.record(
            instance_id=instance.id, success=False,
            message="Credencial rotada: falta probar la conexión"))
        _audit_credential(self._conn, "CREDENCIAL_ROTADA", instance, credential_name, actor)
        self._conn.commit()
        return instance


class RevokeIntegrationCredentialUseCase:
    """Revoca el secreto de una credencial (SDLC-PAY-022). La referencia queda,
    sin secreto detrás: la pantalla la muestra «Sin configurar» y nada puede
    cobrar con ella."""

    def __init__(self, connection, secret_store, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._secret_store = secret_store
        self._instances = SqliteIntegrationInstanceRepository(connection)
        self._checks = SqliteIntegrationHealthCheckRepository(connection)

    def execute(self, *, instance_id: str, credential_name: str, reason: str) -> IntegrationInstance:
        actor = self._authz.require(ConfiguracionPermissions.INTEGRACIONES_SECRETOS)
        if not str(reason or "").strip():
            raise IntegrationsInvalidValueError("Indica por qué se revoca la credencial")
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")
        secret_name = _require_reference(instance, credential_name)
        self._secret_store.delete_secret(secret_name)
        self._checks.save(IntegrationHealthCheck.record(
            instance_id=instance.id, success=False, message="Credencial revocada"))
        _audit_credential(self._conn, "CREDENCIAL_REVOCADA", instance, credential_name, actor,
                          reason=str(reason).strip()[:200])
        self._conn.commit()
        return instance


# ── WebhookEndpoint ──────────────────────────────────────────────────────────

class CreateWebhookEndpointUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._endpoints = SqliteWebhookEndpointRepository(connection)

    def execute(
        self, *, instance_id: str, code: str, path: str,
        signature_scheme: WebhookSignatureScheme | str = WebhookSignatureScheme.NONE,
        signing_secret_reference: str | None = None,
    ) -> WebhookEndpoint:
        self._authz.require(ConfiguracionPermissions.WEBHOOKS_GESTIONAR)
        endpoint = WebhookEndpoint.create(
            instance_id=instance_id, code=code, path=path,
            signature_scheme=WebhookSignatureScheme(signature_scheme),
            signing_secret_reference=signing_secret_reference,
        )
        self._endpoints.save(endpoint)
        self._conn.commit()
        return endpoint


class ChangeWebhookEndpointStatusUseCase:
    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._endpoints = SqliteWebhookEndpointRepository(connection)

    def execute(self, *, endpoint_id: str, action: WebhookEndpointStatusAction) -> WebhookEndpoint:
        self._authz.require(ConfiguracionPermissions.WEBHOOKS_GESTIONAR)
        endpoint = self._endpoints.get(endpoint_id)
        if endpoint is None:
            raise WebhookEndpointNotFoundError(f"Webhook {endpoint_id} no encontrado")

        if action is WebhookEndpointStatusAction.ACTIVATE:
            endpoint.activate()
        elif action is WebhookEndpointStatusAction.DEACTIVATE:
            endpoint.deactivate()

        self._endpoints.save(endpoint)
        self._conn.commit()
        return endpoint


# ── IntegrationHealthCheck ───────────────────────────────────────────────────

class RecordIntegrationHealthCheckUseCase:
    """Manual only — no live network probing. Same "pruebas" boundary
    SET-8/9/10 already established for hardware this repo can't safely
    call out to blind."""

    def __init__(self, connection, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._checks = SqliteIntegrationHealthCheckRepository(connection)

    def execute(self, *, instance_id: str, success: bool, message: str = "") -> IntegrationHealthCheck:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_PROBAR)
        check = IntegrationHealthCheck.record(instance_id=instance_id, success=success, message=message)
        self._checks.save(check)
        self._conn.commit()
        return check


#: Prefijo de los chequeos que hizo la prueba automática. Sólo ésos cuentan
#: para decir «Conectado» (SDLC-PAY-022); uno registrado a mano no.
AUTOMATIC_CHECK_PREFIX = "Prueba automática:"


def _mercado_pago_verifier(token: str, config: dict | None = None):
    from backend.application.services.payment_provider_verification_service import (
        PaymentProviderVerificationService,
    )
    config = config or {}
    return PaymentProviderVerificationService().verify_mercado_pago_token(
        token, environment=config.get("environment") or "PRODUCTION",
        expected_account_id=config.get("account_id"))


#: Código de definición → (nombre de la credencial, verificador). Sólo hay un
#: verificador real hoy; los demás proveedores se siguen registrando a mano.
DEFAULT_CONNECTION_VERIFIERS = {"MERCADOPAGO": ("mp_access_token", _mercado_pago_verifier)}


class TestIntegrationConnectionUseCase:
    """«Probar conexión»: llama al proveedor con la credencial GUARDADA y
    registra el resultado real como chequeo de salud.

    Antes la salud sólo se capturaba a mano ("éxito"/"falla"), así que podía
    decir "éxito" con un token vencido. El token se lee del almacén de secretos
    y nunca sale de aquí: ni a la pantalla ni al mensaje del chequeo.
    """

    __test__ = False  # no es una prueba de pytest pese al nombre

    def __init__(self, connection, secret_store, verifiers=None, *, authorization=None) -> None:
        self._authz = authorization or unwired(ConfiguracionActionAuthorizer)
        self._conn = connection
        self._secret_store = secret_store
        self._verifiers = DEFAULT_CONNECTION_VERIFIERS if verifiers is None else verifiers
        self._definitions = SqliteIntegrationDefinitionRepository(connection)
        self._instances = SqliteIntegrationInstanceRepository(connection)
        self._checks = SqliteIntegrationHealthCheckRepository(connection)

    def execute(self, *, instance_id: str) -> IntegrationHealthCheck:
        self._authz.require(ConfiguracionPermissions.INTEGRACIONES_PROBAR)
        instance = self._instances.get(instance_id)
        if instance is None:
            raise IntegrationInstanceNotFoundError(f"Instancia {instance_id} no encontrada")
        definition = self._definitions.get(instance.definition_id)
        if definition is None or definition.code not in self._verifiers:
            raise IntegrationsInvalidValueError(
                "No hay prueba automática para este proveedor; registra el chequeo a mano.")
        credential_name, verify = self._verifiers[definition.code]
        secret_name = instance.credential_references.get(credential_name)
        if not secret_name:
            raise MissingCredentialError(
                f"La instancia no tiene referencia a la credencial «{credential_name}».")
        # El verificador recibe la configuración no secreta (ambiente, cuenta
        # esperada): «éxito» significa ESA cuenta en ESE ambiente (SDLC-PAY-022).
        result = verify(self._secret_store.get_secret(secret_name) or "", dict(instance.config))
        check = IntegrationHealthCheck.record(
            instance_id=instance.id, success=bool(result.ok),
            message=f"{AUTOMATIC_CHECK_PREFIX} {result.message}")
        self._checks.save(check)
        self._conn.commit()
        return check
