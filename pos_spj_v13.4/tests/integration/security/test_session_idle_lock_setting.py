"""SDLC-ARQ-SESS-002 · migración 407 y parámetro de minutos de inactividad.

Base born-clean (`make_db()`) en memoria; nunca un `.db` real.
"""
from __future__ import annotations

import importlib

import pytest

from backend.application.configuracion.authorization import (
    ConfiguracionActionAuthorizer,
    ConfiguracionAuthorizationPolicy,
)
from backend.application.configuracion.permissions import (
    ALL_CONFIGURACION_PERMISSIONS,
    ConfiguracionPermissions,
)
from backend.application.security.permission_catalog import CANONICAL_MODULE_PERMISSIONS
from backend.application.security.session_lock import (
    DEFAULT_IDLE_LOCK_MINUTES,
    SaveSessionLockSettingsUseCase,
    SessionLockSettings,
)
from backend.domain.settings.exceptions import ConfigurationPermissionDeniedError
from backend.shared.ids import new_uuid
from tests.integration._born_clean_db import make_db

_M407 = "migrations.standalone.407_session_idle_lock"
_PREVIAS = ("208_settings_configuration_governance_schema", "303_configuration_governance_live")


@pytest.fixture
def conn():
    conn = make_db()
    for nombre in _PREVIAS:
        importlib.import_module(f"migrations.standalone.{nombre}").run(conn)
    for rol in ("system_owner", "admin", "cajero"):
        conn.execute("INSERT OR IGNORE INTO roles (id, nombre) VALUES (?,?)", (new_uuid(), rol))
    conn.commit()
    importlib.import_module(_M407).run(conn)
    yield conn
    conn.close()


def _concedido_a(conn) -> set[str]:
    return {str(r[0]) for r in conn.execute(
        "SELECT r.nombre FROM rol_permisos p JOIN roles r ON r.id = p.rol_id"
        " WHERE upper(p.modulo)='CONFIGURACION' AND p.accion='sesion.editar' AND p.permitido=1")}


def test_permission_is_declared_and_in_the_catalog():
    assert ConfiguracionPermissions.SESION_EDITAR == "CONFIGURACION.sesion.editar"
    assert ConfiguracionPermissions.SESION_EDITAR in ALL_CONFIGURACION_PERMISSIONS
    assert "sesion.editar" in CANONICAL_MODULE_PERMISSIONS["CONFIGURACION"]


def test_only_full_access_roles_receive_it(conn):
    assert _concedido_a(conn) == {"system_owner", "admin"}


def test_rerun_adds_nothing(conn):
    antes = conn.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0]
    importlib.import_module(_M407).run(conn)
    assert conn.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0] == antes


def test_registered_in_engine():
    from migrations.engine import MIGRATIONS

    assert any(m.version == "407" and m.module == _M407 for m in MIGRATIONS)


def test_default_is_thirty_minutes(conn):
    assert DEFAULT_IDLE_LOCK_MINUTES == 30
    assert SessionLockSettings(conn).idle_minutes() == 30


def test_saving_requires_the_permission_and_changes_the_value(conn):
    denegado = ConfiguracionActionAuthorizer(
        ConfiguracionAuthorizationPolicy(_Checker(set())), actor=lambda: "u1")
    with pytest.raises(ConfigurationPermissionDeniedError):
        SaveSessionLockSettingsUseCase(conn, authorization=denegado).execute(minutes=10)
    assert SessionLockSettings(conn).idle_minutes() == 30

    permitido = ConfiguracionActionAuthorizer(
        ConfiguracionAuthorizationPolicy(_Checker({ConfiguracionPermissions.SESION_EDITAR})),
        actor=lambda: "u1")
    assert SaveSessionLockSettingsUseCase(conn, authorization=permitido).execute(minutes=10)
    assert SessionLockSettings(conn).idle_minutes() == 10


class _Checker:
    def __init__(self, granted: set[str]) -> None:
        self._granted = granted

    def has_permission(self, user_id: str, permission_code: str) -> bool:
        return permission_code in self._granted
