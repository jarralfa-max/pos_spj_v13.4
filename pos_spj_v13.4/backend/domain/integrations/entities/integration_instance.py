"""IntegrationInstance — SET-19 "Instances"/"Credentials": one configured
instance of an `IntegrationDefinition` for this business (e.g. "our
WhatsApp Business number"). `config` holds non-secret settings (a phone
number id, a webhook path, ...); `credential_references` maps a required
credential name to a `SecretStoreGateway` secret name — never a raw
secret value.

§19: "Los secretos o credenciales no deben guardarse dentro de
connection_parameters. Usar referencia segura." — enforced here exactly
like `backend.domain.device_management.value_objects.connection_profile.
ConnectionProfile` already enforces it for hardware connections
(independently reimplemented, not imported — bounded-context
independence): `config` is scanned for secret-looking keys and rejected
outright.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from backend.domain.integrations.exceptions import IntegrationsInvalidValueError
from backend.shared.ids import new_uuid, validate_uuidv7

_SECRET_LIKE_SUBSTRINGS = (
    "password", "secret", "token", "credential", "apikey", "api_key",
    "privatekey", "private_key", "auth",
)


def _assert_no_secret_like_keys(config: dict) -> None:
    offenders = [
        key for key in config
        if any(marker in key.strip().lower().replace(" ", "") for marker in _SECRET_LIKE_SUBSTRINGS)
    ]
    if offenders:
        raise IntegrationsInvalidValueError(
            f"config no puede contener claves con apariencia de secreto: {offenders}. "
            "Usa credential_references (SecretStoreGateway) en su lugar."
        )


#: Ambiente del proveedor (SDLC-PAY-022, decisión del responsable 2026-11-02:
#: sandbox y producción en la misma pantalla; sólo Sistemas cambia de ambiente,
#: con el permiso de secretos). Vive en `config["environment"]`; una instancia
#: sin él es de PRODUCCIÓN (así estaban todas antes).
ENVIRONMENT_KEY = "environment"
ENVIRONMENT_PRODUCTION = "PRODUCTION"
ENVIRONMENT_SANDBOX = "SANDBOX"
ENVIRONMENTS = (ENVIRONMENT_PRODUCTION, ENVIRONMENT_SANDBOX)


def _normalize_environment(config: dict) -> None:
    if ENVIRONMENT_KEY not in config:
        return
    value = str(config[ENVIRONMENT_KEY] or "").strip().upper()
    if value not in ENVIRONMENTS:
        raise IntegrationsInvalidValueError(
            f"Ambiente inválido {config[ENVIRONMENT_KEY]!r}: usa {', '.join(ENVIRONMENTS)}")
    config[ENVIRONMENT_KEY] = value


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class IntegrationInstance:
    id: str
    definition_id: str
    name: str
    config: dict = field(default_factory=dict)
    credential_references: dict = field(default_factory=dict)
    active: bool = True
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)

    @classmethod
    def create(
        cls, *, definition_id: str, name: str, config: dict | None = None,
        credential_references: dict | None = None,
    ) -> "IntegrationInstance":
        if not name.strip():
            raise IntegrationsInvalidValueError("name es obligatorio")
        config = dict(config or {})
        _assert_no_secret_like_keys(config)
        _normalize_environment(config)
        return cls(
            id=new_uuid(), definition_id=validate_uuidv7(definition_id), name=name.strip(), config=config,
            credential_references=dict(credential_references or {}),
        )

    def _touch(self) -> None:
        self.updated_at = _utcnow()

    @property
    def environment(self) -> str:
        return str(self.config.get(ENVIRONMENT_KEY) or ENVIRONMENT_PRODUCTION)

    def update_details(self, *, name: str, config: dict | None = None) -> None:
        if not name.strip():
            raise IntegrationsInvalidValueError("name es obligatorio")
        config = dict(config or {})
        _assert_no_secret_like_keys(config)
        _normalize_environment(config)
        # Editar no cambia el ambiente (SDLC-PAY-022): eso es `set_environment`,
        # con su propio permiso. Si no viene, se conserva el actual.
        requested = config.get(ENVIRONMENT_KEY, self.environment)
        if requested != self.environment:
            raise IntegrationsInvalidValueError(
                "El ambiente no se cambia al editar; usa «Cambiar ambiente»")
        if ENVIRONMENT_KEY in self.config or ENVIRONMENT_KEY in config:
            config[ENVIRONMENT_KEY] = self.environment
        self.name = name.strip()
        self.config = config
        self._touch()

    def set_environment(self, environment: str) -> None:
        config = dict(self.config)
        config[ENVIRONMENT_KEY] = environment
        _normalize_environment(config)
        self.config = config
        self._touch()

    def activate(self) -> None:
        self.active = True
        self._touch()

    def deactivate(self) -> None:
        self.active = False
        self._touch()

    def set_credential_reference(self, credential_name: str, secret_name: str) -> None:
        self.credential_references[credential_name] = secret_name
        self._touch()
