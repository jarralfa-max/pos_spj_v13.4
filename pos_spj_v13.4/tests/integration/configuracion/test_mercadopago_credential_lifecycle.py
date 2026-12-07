"""SDLC-PAY-022 — Access Token de Mercado Pago: ambiente, rotación, revocación,
fuente única y «Conectado» sólo tras una verificación real de la cuenta.

Ninguna prueba sale a la red: el SDK es un doble que responde como
``GET /users/me``.
"""
from __future__ import annotations

import pytest

from backend.application.dto.diagnostics import DiagnosticResult
from backend.application.queries.configuracion.workspace_query_service import (
    ConfiguracionWorkspaceQueryService,
)
from backend.application.services.payment_provider_verification_service import (
    PaymentProviderVerificationService,
)
from backend.application.use_cases.configuracion.integration_management_use_cases import (
    ChangeIntegrationEnvironmentUseCase,
    CreateIntegrationDefinitionUseCase,
    CreateIntegrationInstanceUseCase,
    RecordIntegrationHealthCheckUseCase,
    RevokeIntegrationCredentialUseCase,
    RotateIntegrationCredentialUseCase,
    SetIntegrationInstanceCredentialUseCase,
    TestIntegrationConnectionUseCase,
    UpdateIntegrationInstanceUseCase,
)
from backend.domain.integrations.enums import IntegrationCategory
from backend.domain.integrations.exceptions import (
    IntegrationsInvalidValueError,
    MissingCredentialError,
)
from backend.infrastructure.integrations.mercadopago_credential_resolver import (
    resolve_mercadopago_credential,
)
from backend.security.secrets.secret_store_gateway import SecretReference
from tests.integration._born_clean_db import make_db

TOKEN = "APP_USR-secreto-que-no-debe-salir"


class _Store:
    """Almacén de secretos en memoria con la misma forma que el real."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.rotated: dict[str, str] = {}

    def _ref(self, name):
        return SecretReference(name, "****", self.rotated[name], "ACTIVE")

    def set_secret(self, name, value):
        self.values[name] = value
        self.rotated[name] = "2000-01-01T00:00:00+00:00"
        return self._ref(name)

    def get_secret(self, name):
        return self.values.get(name)

    def describe(self, name):
        return self._ref(name) if name in self.values else None

    def rotate_secret(self, name, new_value):
        assert name in self.values
        self.values[name] = new_value
        self.rotated[name] = "2999-01-01T00:00:00+00:00"   # después de toda prueba previa
        return self._ref(name)

    def delete_secret(self, name):
        self.values.pop(name, None)


class _FakeSdk:
    def __init__(self, answer):
        self._answer = answer

    def user(self):
        return self

    def get(self):
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


@pytest.fixture
def conn():
    c = make_db()
    yield c
    c.close()


def _instancia(conn, store, *, name="Producción", config=None, token=TOKEN):
    defn = conn.execute("SELECT id FROM integration_definitions WHERE code='MERCADOPAGO'").fetchone()
    definition_id = defn[0] if defn else CreateIntegrationDefinitionUseCase(conn).execute(
        code="MERCADOPAGO", name="Mercado Pago", category=IntegrationCategory.PAYMENTS,
        required_credential_names=("mp_access_token",)).id
    instance = CreateIntegrationInstanceUseCase(conn).execute(
        definition_id=definition_id, name=name, config=config)
    SetIntegrationInstanceCredentialUseCase(conn, store).execute(
        instance_id=instance.id, credential_name="mp_access_token",
        secret_name=f"mp_access_token_{instance.id[-6:]}", secret_value=token)
    return instance


def _verificador(answer):
    service = PaymentProviderVerificationService(sdk_factory=lambda token: _FakeSdk(answer))

    def verify(token, config):
        return service.verify_mercado_pago_token(
            token, environment=config.get("environment") or "PRODUCTION",
            expected_account_id=config.get("account_id"))
    return {"MERCADOPAGO": ("mp_access_token", verify)}


def _estado(conn, store, instance):
    ref = conn.execute("SELECT credential_references_json FROM integration_instances WHERE id=?",
                       (instance.id,)).fetchone()
    import json
    secret = json.loads(ref[0])["mp_access_token"]
    return ConfiguracionWorkspaceQueryService(conn, store).get_credential_status(secret, instance.id)


def test_guardado_no_es_conectado_hasta_la_prueba_automatica(conn):
    store = _Store()
    instance = _instancia(conn, store)
    assert _estado(conn, store, instance) == "Configurado (sin verificar)"
    # Un chequeo capturado a mano no convierte la credencial en «Conectado».
    RecordIntegrationHealthCheckUseCase(conn).execute(instance_id=instance.id, success=True,
                                                      message="me dijeron que sí")
    assert _estado(conn, store, instance) == "Configurado (sin verificar)"
    check = TestIntegrationConnectionUseCase(
        conn, store, _verificador({"status": 200, "response": {"id": 123}})
    ).execute(instance_id=instance.id)
    assert check.success and TOKEN not in check.message and "123" in check.message
    assert _estado(conn, store, instance) == "Conectado"


def test_la_prueba_valida_la_cuenta_y_el_ambiente(conn):
    store = _Store()
    otra = _instancia(conn, store, name="Otra cuenta", config={"account_id": "999"})
    check = TestIntegrationConnectionUseCase(
        conn, store, _verificador({"status": 200, "response": {"id": 123}})
    ).execute(instance_id=otra.id)
    assert not check.success and "999" in check.message
    assert _estado(conn, store, otra) == "Falla de conexión"

    prueba = _instancia(conn, store, name="Token de pruebas", token="TEST-123")
    check = TestIntegrationConnectionUseCase(
        conn, store, _verificador({"status": 200, "response": {"id": 1}})
    ).execute(instance_id=prueba.id)
    assert not check.success and "producción" in check.message

    rechazado = _instancia(conn, store, name="Rechazado")
    check = TestIntegrationConnectionUseCase(
        conn, store, _verificador({"status": 401, "response": {"message": "invalid"}})
    ).execute(instance_id=rechazado.id)
    assert not check.success and "401" in check.message

    sin_red = _instancia(conn, store, name="Sin red")
    check = TestIntegrationConnectionUseCase(
        conn, store, _verificador(ConnectionError("x"))).execute(instance_id=sin_red.id)
    assert not check.success and "Sin conexión" in check.message


def test_rotar_y_revocar_dejan_rastro_e_invalidan_la_prueba(conn):
    store = _Store()
    instance = _instancia(conn, store)
    TestIntegrationConnectionUseCase(
        conn, store, _verificador({"status": 200, "response": {"id": 1}})).execute(
        instance_id=instance.id)
    assert _estado(conn, store, instance) == "Conectado"

    RotateIntegrationCredentialUseCase(conn, store).execute(
        instance_id=instance.id, credential_name="mp_access_token", new_value="APP_USR-nuevo")
    assert "APP_USR-nuevo" in store.values.values()
    assert _estado(conn, store, instance) != "Conectado"

    with pytest.raises(IntegrationsInvalidValueError, match="por qué"):
        RevokeIntegrationCredentialUseCase(conn, store).execute(
            instance_id=instance.id, credential_name="mp_access_token", reason=" ")
    RevokeIntegrationCredentialUseCase(conn, store).execute(
        instance_id=instance.id, credential_name="mp_access_token", reason="token filtrado")
    assert _estado(conn, store, instance) == "Sin configurar"

    acciones = [r[0] for r in conn.execute(
        "SELECT accion FROM audit_logs WHERE entidad_id=? ORDER BY rowid", (instance.id,))]
    assert acciones == ["CREDENCIAL_ROTADA", "CREDENCIAL_REVOCADA"]
    detalles = " ".join(str(r[0]) for r in conn.execute(
        "SELECT valor_despues FROM audit_logs WHERE entidad_id=?", (instance.id,)))
    assert "APP_USR" not in detalles and "token filtrado" in detalles


def test_el_ambiente_tiene_su_propio_cambio_y_no_se_edita_de_paso(conn):
    store = _Store()
    instance = _instancia(conn, store)
    with pytest.raises(IntegrationsInvalidValueError, match="Cambiar ambiente"):
        UpdateIntegrationInstanceUseCase(conn).execute(
            instance_id=instance.id, name="Producción", config={"environment": "SANDBOX"})
    ChangeIntegrationEnvironmentUseCase(conn).execute(instance_id=instance.id,
                                                      environment="sandbox")
    fila = conn.execute("SELECT accion, valor_antes, valor_despues FROM audit_logs"
                        " WHERE entidad_id=?", (instance.id,)).fetchone()
    assert fila[0] == "AMBIENTE_CAMBIADO" and "PRODUCTION" in fila[1] and "SANDBOX" in fila[2]
    # Editar otros datos conserva el ambiente.
    editada = UpdateIntegrationInstanceUseCase(conn).execute(
        instance_id=instance.id, name="Pruebas", config={"account_id": "1"})
    assert editada.environment == "SANDBOX"
    with pytest.raises(IntegrationsInvalidValueError, match="Ambiente inválido"):
        ChangeIntegrationEnvironmentUseCase(conn).execute(instance_id=instance.id,
                                                          environment="QA")


def test_fuente_unica_del_token_por_ambiente_sin_adivinar(conn):
    store = _Store()
    with pytest.raises(MissingCredentialError, match="no está dado de alta"):
        resolve_mercadopago_credential(conn, store)
    produccion = _instancia(conn, store, config={"account_id": "42"})
    sandbox = _instancia(conn, store, name="Sandbox", config={"environment": "SANDBOX"},
                         token="TEST-sandbox")
    cred = resolve_mercadopago_credential(conn, store)
    assert (cred.access_token, cred.instance_id, cred.account_id) == (TOKEN, produccion.id, "42")
    assert TOKEN not in repr(cred)
    assert resolve_mercadopago_credential(conn, store, environment="SANDBOX").instance_id \
        == sandbox.id
    # Dos instancias activas del mismo ambiente: no se elige una en silencio.
    _instancia(conn, store, name="Producción 2")
    with pytest.raises(MissingCredentialError, match="exactamente una"):
        resolve_mercadopago_credential(conn, store)
    # Nada se crea al resolver.
    assert conn.execute("SELECT COUNT(*) FROM integration_instances").fetchone()[0] == 3
