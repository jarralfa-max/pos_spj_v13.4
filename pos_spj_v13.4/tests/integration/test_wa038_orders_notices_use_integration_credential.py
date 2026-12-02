"""SDLC-WA-038: los avisos de Pedidos por WhatsApp usan la credencial guardada en
Configuración → Integraciones, no sólo variables de entorno.

Antes `OrdersDeliveryWhatsAppClient` construía `WhatsAppClient()` sin conexión, y
sin conexión el cliente sólo lee el entorno: en una instalación configurada desde
la pantalla «listo para recoger», «va en camino», «entregado» y «ajuste de peso»
no salían.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from backend.application.use_cases.configuracion.integration_management_use_cases import (
    CreateIntegrationDefinitionUseCase,
    CreateIntegrationInstanceUseCase,
    SetIntegrationInstanceCredentialUseCase,
)
from backend.domain.integrations.enums import IntegrationCategory
from backend.infrastructure.db.schema.integrations_schema import create_integrations_schema
from backend.infrastructure.integrations.orders_delivery_notice_outbox import (
    OrdersDeliveryNoticeOutbox,
)
from backend.infrastructure.integrations.orders_delivery_whatsapp_client import (
    OrdersDeliveryWhatsAppClient,
)
from backend.security.secrets.encrypted_local_secret_store import EncryptedLocalSecretStore


class _Allow:
    def require(self, *_a, **_k):
        return None


class _Response:
    def __init__(self, body):
        self._body = body

    def read(self):
        return json.dumps(self._body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def configured(tmp_path, monkeypatch):
    for var in ("WA_INTERNAL_API_KEY", "INTERNAL_API_KEY", "WA_BASE_URL",
                "WA_INTEGRATION_INSTANCE_ID"):
        monkeypatch.delenv(var, raising=False)
    conn = sqlite3.connect(tmp_path / "erp.db")
    create_integrations_schema(conn)
    definition = CreateIntegrationDefinitionUseCase(conn, authorization=_Allow()).execute(
        code="WHATSAPP", name="WhatsApp", category=IntegrationCategory.MESSAGING,
        required_credential_names=("wa_internal_api_key",))
    instance = CreateIntegrationInstanceUseCase(conn, authorization=_Allow()).execute(
        definition_id=definition.id, name="Matriz")
    vault = EncryptedLocalSecretStore(store_dir=tmp_path / "vault")
    SetIntegrationInstanceCredentialUseCase(conn, vault, authorization=_Allow()).execute(
        instance_id=instance.id, credential_name="wa_internal_api_key",
        secret_name="wa-interna", secret_value="clave-de-integraciones")
    enviados = []

    def fake_urlopen(request, timeout=None):
        enviados.append(request)
        return _Response({"ok": True})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    yield conn, vault, enviados
    conn.close()


def test_notice_is_sent_with_the_credential_saved_in_integraciones(configured):
    conn, vault, enviados = configured
    outbox = OrdersDeliveryNoticeOutbox(
        conn, whatsapp=OrdersDeliveryWhatsAppClient(secret_gateway=vault))
    assert outbox._send("pedido_listo", "+525512345678", {"order_number": "P-1"}) is True
    assert len(enviados) == 1
    assert enviados[0].headers.get("X-signature")


def test_default_outbox_client_is_bound_to_the_connection(configured):
    conn, _vault, _ = configured
    cliente = OrdersDeliveryNoticeOutbox(conn)._whatsapp
    assert cliente._connection is conn
