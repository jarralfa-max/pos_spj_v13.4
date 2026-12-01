"""SDLC-WA-008 — todo secreto del canal se resuelve por el almacén de secretos.

- El token de acceso de Mercado Pago y la llave hacia el ERP se guardan como
  credenciales de la instancia WHATSAPP (referencia en Integraciones, valor en
  el almacén) y el canal los lee de ahí, no sólo del entorno.
- Ya no se lee `configuraciones.wa_*` en claro (el responsable confirmó que
  ninguna instalación lo usa). Sin instancia, sólo queda el entorno.
- Nadie lee las columnas de token de `whatsapp_numeros`.
"""
from __future__ import annotations

import ast
import sqlite3
from pathlib import Path

import pytest

from backend.application.use_cases.configuracion.integration_management_use_cases import (
    CreateIntegrationDefinitionUseCase,
    CreateIntegrationInstanceUseCase,
    SetIntegrationInstanceCredentialUseCase,
)
from backend.domain.integrations.enums import IntegrationCategory
from backend.infrastructure.db.schema.integrations_schema import create_integrations_schema
from backend.infrastructure.integrations.whatsapp_credential_resolver import read_whatsapp_setting
from backend.security.secrets.encrypted_local_secret_store import EncryptedLocalSecretStore
from whatsapp_service.infrastructure.secrets.secret_store import SecretStore

_REPO = Path(__file__).resolve().parents[2]


class _Allow:
    """Autorizador de prueba: la regla bajo prueba es la lectura del canal."""

    def require(self, *_args, **_kwargs):
        return None


@pytest.fixture()
def channel(tmp_path, monkeypatch):
    path = tmp_path / "erp.sqlite"
    conn = sqlite3.connect(path)
    create_integrations_schema(conn)
    definition = CreateIntegrationDefinitionUseCase(conn, authorization=_Allow()).execute(
        code="WHATSAPP", name="WhatsApp", category=IntegrationCategory.MESSAGING,
        required_credential_names=("wa_meta_token",),
    )
    instance = CreateIntegrationInstanceUseCase(conn, authorization=_Allow()).execute(
        definition_id=definition.id, name="Matriz")
    vault = EncryptedLocalSecretStore(store_dir=tmp_path / "vault")
    save = SetIntegrationInstanceCredentialUseCase(conn, vault, authorization=_Allow())
    store = SecretStore(lambda: str(path), secret_gateway=vault, instance_id=instance.id)
    monkeypatch.setattr("whatsapp_service.config.settings._secret_store", store)
    yield conn, path, instance, save
    conn.close()


def test_mercadopago_access_token_comes_from_the_secret_store(channel, monkeypatch):
    conn, path, instance, save = channel
    monkeypatch.setattr("whatsapp_service.config.settings.MP_ACCESS_TOKEN", "del-entorno")
    from whatsapp_service.config import settings

    save.execute(instance_id=instance.id, credential_name="wa_mp_access_token",
                 secret_name="mp-matriz", secret_value="APP_USR-almacen")

    assert settings.get_mp_access_token() == "APP_USR-almacen"
    assert "APP_USR-almacen" not in path.read_bytes().decode("utf-8", errors="ignore")


def test_erp_api_key_comes_from_the_secret_store(channel, monkeypatch):
    conn, path, instance, save = channel
    monkeypatch.setenv("ERP_API_KEY", "del-entorno")
    from whatsapp_service.config import settings
    from whatsapp_service.erp.bridge import ERPBridge

    save.execute(instance_id=instance.id, credential_name="wa_erp_api_key",
                 secret_name="erp-key", secret_value="llave-almacen")

    assert settings.get_erp_api_key() == "llave-almacen"
    bridge = ERPBridge(":memory:", api_url="http://erp.local")
    try:
        assert bridge._api_key == "llave-almacen"
    finally:
        bridge.close()


def test_plaintext_configuraciones_is_never_read():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE configuraciones (clave TEXT PRIMARY KEY, valor TEXT)")
    conn.execute("INSERT INTO configuraciones VALUES ('wa_meta_token', 'token-en-claro')")
    conn.execute("INSERT INTO configuraciones VALUES ('wa_base_url', 'http://en-claro')")

    assert read_whatsapp_setting(conn, "meta_token", secret_gateway=None) is None
    assert read_whatsapp_setting(conn, "base_url", secret_gateway=None) is None


def test_mercadopago_callers_resolve_the_token_at_call_time():
    """`MP_ACCESS_TOKEN` es sólo el respaldo de entorno: ningún llamador lo usa
    directamente."""
    offenders = []
    for rel in ("whatsapp_service/flows/pago_flow.py", "whatsapp_service/webhook/mercadopago.py",
                "whatsapp_service/infrastructure/providers/mercadopago/gateway.py",
                "whatsapp_service/main.py"):
        tree = ast.parse((_REPO / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "MP_ACCESS_TOKEN":
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == []


def test_no_production_code_reads_plaintext_channel_tokens():
    offenders = []
    for root in ("whatsapp_service", "pos_spj_v13.4/backend", "pos_spj_v13.4/frontend"):
        for path in (_REPO / root).rglob("*.py"):
            if "tests" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "whatsapp_numeros" in text and ("meta_token" in text or "twilio_token" in text):
                offenders.append(str(path.relative_to(_REPO)))
            if "FROM configuraciones WHERE clave=?" in text and '"wa_" + key' in text:
                offenders.append(str(path.relative_to(_REPO)))
    assert offenders == []
