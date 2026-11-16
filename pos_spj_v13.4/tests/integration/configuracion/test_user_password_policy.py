"""SDLC-SEC-001: la contraseña de usuario llega en claro al caso de uso, que aplica
`PasswordPolicy` y hashea con el algoritmo primario (Argon2id).

Antes el presenter de Configuración hasheaba con bcrypt y mandaba un
`password_hash` hecho; el caso de uso guardaba cualquier cadena como hash y la
política nunca corría. El alta de dueño y la recuperación también usaban bcrypt.
"""
from __future__ import annotations

import dataclasses
import inspect
from datetime import datetime, timezone

import pytest

from backend.application.commands.settings_commands import SaveUserCommand
from backend.application.configuracion.authorization import ConfiguracionAuthorizationPolicy
from backend.application.configuracion.settings_services import UserManagementService
from backend.application.use_cases.save_user_use_case import SaveUserUseCase
from backend.infrastructure.db.repositories.settings.user_directory_repository import (
    SqliteUserDirectoryRepository,
)
from backend.security.credentials.errors import PasswordPolicyViolationError
from backend.security.credentials.password_hasher import (
    Argon2idPasswordHasher,
    BcryptPasswordHasher,
)
from backend.shared.ids import new_uuid
from tests.integration._born_clean_db import make_db

FUERTE = "Cajera-Segura-2026!"


@pytest.fixture
def conn():
    connection = make_db()
    import importlib

    importlib.import_module("migrations.standalone.047_v13_schema").up(connection)
    yield connection
    connection.close()


@pytest.fixture
def branch_id(conn):
    return str(conn.execute("SELECT id FROM sucursales LIMIT 1").fetchone()[0])


def _uc(conn):
    return SaveUserUseCase(UserManagementService(SqliteUserDirectoryRepository(conn)),
                           authorization=ConfiguracionAuthorizationPolicy.permissive_for_tests())


def _cmd(branch_id, **kw):
    base = dict(operation_id=new_uuid(), branch_id=branch_id, user_name="admin",
                username="ana", full_name="Ana", email="a@x.mx", role="cajero", active=True)
    base.update(kw)
    return SaveUserCommand(**base)


def _hash(conn, username="ana") -> str | None:
    row = conn.execute("SELECT password_hash FROM usuarios WHERE usuario=?", (username,)).fetchone()
    return None if row is None else str(row[0])


def test_the_command_carries_the_plain_password_not_a_hash():
    nombres = {f.name for f in dataclasses.fields(SaveUserCommand)}
    assert "password" in nombres
    assert "password_hash" not in nombres


def test_a_weak_password_is_rejected_and_nothing_is_saved(conn, branch_id):
    with pytest.raises(PasswordPolicyViolationError):
        _uc(conn).execute(_cmd(branch_id, password="secreto123"))
    assert _hash(conn) is None


def test_a_new_user_needs_a_password(conn, branch_id):
    with pytest.raises(ValueError):
        _uc(conn).execute(_cmd(branch_id, password=""))
    assert _hash(conn) is None


def test_a_strong_password_is_stored_as_argon2id(conn, branch_id):
    _uc(conn).execute(_cmd(branch_id, password=FUERTE))
    guardado = _hash(conn)
    assert Argon2idPasswordHasher.is_argon2id_hash(guardado)
    assert Argon2idPasswordHasher().verify(FUERTE, guardado)


def test_editing_without_a_password_keeps_the_existing_hash(conn, branch_id):
    result = _uc(conn).execute(_cmd(branch_id, password=FUERTE))
    antes = _hash(conn)
    _uc(conn).execute(_cmd(branch_id, user_id=result.entity_id, full_name="Ana M.", password=""))
    assert _hash(conn) == antes


def test_changing_to_a_weak_password_is_rejected(conn, branch_id):
    result = _uc(conn).execute(_cmd(branch_id, password=FUERTE))
    antes = _hash(conn)
    with pytest.raises(PasswordPolicyViolationError):
        _uc(conn).execute(_cmd(branch_id, user_id=result.entity_id, password="corta"))
    assert _hash(conn) == antes


def test_the_presenter_no_longer_hashes():
    from frontend.desktop.modules.configuracion import configuracion_presenter

    fuente = inspect.getsource(configuracion_presenter)
    assert "bcrypt" not in fuente
    assert "password_hash" not in fuente


def test_owner_provisioning_and_recovery_use_the_primary_hasher():
    """Alta de dueño y recuperación con el mismo hasher que el login."""
    from frontend.desktop.shell import desktop_shell_authentication_composition as comp

    fuente = inspect.getsource(comp.build_authentication_coordinator)
    assert "BcryptPasswordHasher()," not in fuente.replace("legacy=(BcryptPasswordHasher(),)", "")
    assert "primary_password_hasher()" in fuente


def test_a_legacy_bcrypt_hash_still_logs_in_and_is_rehashed(conn, branch_id):
    from backend.security.authentication.authenticate_user_use_case import AuthenticateUserUseCase
    from backend.security.authentication.authentication_attempt_repository import (
        SqliteAuthenticationAttemptRepository,
    )
    from backend.security.authentication.user_credentials import SqliteUserCredentialsRepository
    from backend.security.credentials.password_verification import default_password_verifier
    from backend.security.sessions.account_lockout_policy import AccountLockoutPolicy
    from backend.security.sessions.session_manager import SessionManager
    from backend.security.sessions.session_repository import InMemorySessionRepository

    conn.execute(
        "INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id, activo)"
        " VALUES (?,?,?,?,?,?,1)",
        (new_uuid(), "Viejo", "viejo", BcryptPasswordHasher().hash(FUERTE), "cajero", branch_id))
    conn.commit()
    AuthenticateUserUseCase(
        credentials_repository=SqliteUserCredentialsRepository(conn),
        attempt_repository=SqliteAuthenticationAttemptRepository(conn),
        password_verifier=default_password_verifier(),
        lockout_policy=AccountLockoutPolicy(failed_attempt_limit=5, lockout_duration_seconds=900),
        session_manager=SessionManager(session_repository=InMemorySessionRepository()),
    ).execute(username="viejo", password=FUERTE, now=datetime.now(timezone.utc))
    assert Argon2idPasswordHasher.is_argon2id_hash(_hash(conn, "viejo"))
