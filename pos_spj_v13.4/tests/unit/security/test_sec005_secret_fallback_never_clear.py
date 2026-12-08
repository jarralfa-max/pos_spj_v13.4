"""SDLC-SEC-005 (parte 3) — un error del Administrador de credenciales no deja la
llave maestra en claro.

El intent decía: «sin pywin32 la llave maestra se guarda en claro y cualquier
error de Credential Manager cae al archivo». SDLC-ARQ-INST-003 (a971e345) ya
hizo que el almacén cifrado falle cerrado en Windows sin DPAPI; estas pruebas
fijan el recorrido COMPLETO de `build_default_secret_store`: cofre roto →
respaldo en archivo → nunca en claro.
"""
from __future__ import annotations

import sys
import types

import pytest
from cryptography.fernet import Fernet

from backend.security.secrets import default_secret_store, encrypted_local_secret_store as module
from backend.security.secrets.default_secret_store import build_default_secret_store
from backend.security.secrets.encrypted_local_secret_store import EncryptedLocalSecretStore
from backend.security.secrets.errors import SecretStoreUnavailableError
from backend.shared.app_paths import LAYOUT_INSTALLED, AppPaths
from backend.shared.install_config import DATA_SCOPE_USER, InstallConfig


def _paths(tmp_path) -> AppPaths:
    return AppPaths(base_dir=tmp_path / "app", data_dir=tmp_path / "data",
                    layout=LAYOUT_INSTALLED, install_config=InstallConfig(data_scope=DATA_SCOPE_USER))


@pytest.fixture()
def broken_vault(monkeypatch):
    from backend.security.secrets import windows_credential_manager_secret_store as vault_module

    def _boom():
        raise OSError("Administrador de credenciales no disponible")

    monkeypatch.setattr(vault_module, "WindowsCredentialManagerSecretStore", _boom)
    monkeypatch.setattr(default_secret_store.sys, "platform", "win32")
    monkeypatch.setattr(module.sys, "platform", "win32")


def test_vault_error_without_pywin32_fails_closed_and_writes_no_key(tmp_path, monkeypatch,
                                                                    broken_vault):
    monkeypatch.setitem(sys.modules, "win32crypt", None)

    with pytest.raises(SecretStoreUnavailableError):
        build_default_secret_store(_paths(tmp_path))

    assert list(tmp_path.rglob("master.key")) == []


def test_vault_error_with_dpapi_falls_back_to_a_protected_key(tmp_path, monkeypatch,
                                                              broken_vault):
    fake = types.ModuleType("win32crypt")
    fake.CryptProtectData = lambda data, *a: b"DPAPI|" + data[::-1]
    fake.CryptUnprotectData = lambda blob, *a: ("d", blob.split(b"|", 1)[1][::-1])
    monkeypatch.setitem(sys.modules, "win32crypt", fake)

    store = build_default_secret_store(_paths(tmp_path))
    store.set_secret("pagos", "sk_live")

    assert isinstance(store, EncryptedLocalSecretStore)
    (llave,) = tmp_path.rglob("master.key")
    contenido = llave.read_bytes()
    with pytest.raises(ValueError):
        Fernet(contenido)  # lo guardado no es una llave Fernet usable en claro
    assert b"sk_live" not in next(tmp_path.rglob("secret_store.enc.json")).read_bytes()
