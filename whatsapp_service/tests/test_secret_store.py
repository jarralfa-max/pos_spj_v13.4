"""WA-1 §1: `SecretStore` — lectura de la instancia WHATSAPP con cache TTL.

Antes de esto, cada lectura de secreto reabría una conexión SQLite nueva
(sin caching) en cada llamada a `send_message`/webhook
(whatsapp_security_audit.md, Hallazgo 1).
"""
from __future__ import annotations

import sqlite3
import time

from whatsapp_service.infrastructure.secrets.secret_store import SecretStore


class _Allow:
    def require(self, *_args, **_kwargs):
        return None


def _db_with_config(tmp_path, clave: str, valor: str):
    """SDLC-WA-008: la credencial vive en la instancia WHATSAPP (referencia) y
    en el almacén (valor); `configuraciones.wa_*` en claro ya no se lee."""
    from backend.application.use_cases.configuracion.integration_management_use_cases import (
        CreateIntegrationDefinitionUseCase, CreateIntegrationInstanceUseCase,
        SetIntegrationInstanceCredentialUseCase,
    )
    from backend.domain.integrations.enums import IntegrationCategory
    from backend.infrastructure.db.schema.integrations_schema import create_integrations_schema
    from backend.security.secrets.encrypted_local_secret_store import EncryptedLocalSecretStore

    db_path = str(tmp_path / "whatsapp_service.erp.sqlite")
    conn = sqlite3.connect(db_path)
    create_integrations_schema(conn)
    definition = CreateIntegrationDefinitionUseCase(conn, authorization=_Allow()).execute(
        code="WHATSAPP", name="WhatsApp", category=IntegrationCategory.MESSAGING)
    instance = CreateIntegrationInstanceUseCase(conn, authorization=_Allow()).execute(
        definition_id=definition.id, name="Matriz")
    vault = EncryptedLocalSecretStore(store_dir=tmp_path / "vault")
    SetIntegrationInstanceCredentialUseCase(conn, vault, authorization=_Allow()).execute(
        instance_id=instance.id, credential_name=clave, secret_name="wa-secret", secret_value=valor)
    conn.close()
    store = SecretStore(lambda: db_path, secret_gateway=vault, instance_id=instance.id)
    return store, vault


def _rotate(vault, value):
    vault.set_secret("wa-secret", value)


def test_get_reads_from_db_first(tmp_path):
    store, _ = _db_with_config(tmp_path, "wa_meta_token", "db-value")
    assert store.get("meta_token", "env-fallback") == "db-value"


def test_plaintext_configuraciones_is_not_a_source(tmp_path):
    """SDLC-WA-008: sin instancia, un valor en `configuraciones` no se usa."""
    db_path = str(tmp_path / "legacy.sqlite")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE configuraciones (clave TEXT PRIMARY KEY, valor TEXT)")
    conn.execute("INSERT INTO configuraciones VALUES ('wa_meta_token', 'en-claro')")
    conn.commit()
    conn.close()
    assert SecretStore(lambda: db_path).get("meta_token", "env-fallback") == "env-fallback"


def test_get_falls_back_to_env_when_db_has_no_row(tmp_path):
    db_path = str(tmp_path / "empty.db")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE configuraciones (clave TEXT PRIMARY KEY, valor TEXT)")
    conn.commit()
    conn.close()

    store = SecretStore(lambda: db_path)
    assert store.get("meta_token", "env-fallback") == "env-fallback"


def test_get_falls_back_to_env_when_db_path_missing():
    store = SecretStore(lambda: "")
    assert store.get("meta_token", "env-fallback") == "env-fallback"


def test_rotation_is_visible_even_with_a_legacy_ttl_argument(tmp_path):
    store, vault = _db_with_config(tmp_path, "wa_meta_token", "first-value")
    store = SecretStore(store._db_path_getter, ttl_seconds=60.0, secret_gateway=vault,
                        instance_id=store._instance_id)

    assert store.get("meta_token") == "first-value"

    # Rota el valor en el almacén sin pasar por la cache.
    _rotate(vault, "second-value")

    # A different process rotated the credential; no stale value is allowed.
    assert store.get("meta_token") == "second-value"


def test_clear_cache_forces_fresh_read(tmp_path):
    store, vault = _db_with_config(tmp_path, "wa_meta_token", "first-value")
    store = SecretStore(store._db_path_getter, ttl_seconds=60.0, secret_gateway=vault,
                        instance_id=store._instance_id)
    assert store.get("meta_token") == "first-value"

    _rotate(vault, "second-value")

    store.clear_cache()
    assert store.get("meta_token") == "second-value"


def test_get_expires_cache_after_ttl(tmp_path):
    store, vault = _db_with_config(tmp_path, "wa_meta_token", "first-value")
    store = SecretStore(store._db_path_getter, ttl_seconds=0.05, secret_gateway=vault,
                        instance_id=store._instance_id)
    assert store.get("meta_token") == "first-value"

    _rotate(vault, "second-value")

    time.sleep(0.1)
    assert store.get("meta_token") == "second-value"


def test_mask_matches_credential_service_pattern():
    assert SecretStore.mask("EAAGabcdef1234567890XYZ") == "EAAG" + "*" * 15 + "0XYZ"
    assert SecretStore.mask("short") == "***"
    assert SecretStore.mask("") == "***"
