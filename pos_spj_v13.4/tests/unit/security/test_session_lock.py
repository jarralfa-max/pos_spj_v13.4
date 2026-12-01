"""SDLC-ARQ-SESS-002: bloqueo por inactividad, desbloqueo del mismo usuario y TTL.

Antes `SessionManager` no tenía lock/unlock y nada llamaba a `touch` ni a
`get_active_session`: el TTL de 8 h y `SessionStatus.LOCKED` eran letra muerta.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.application.security.session_lock import SessionLockService, SessionLockState
from backend.security.authentication.errors import AuthenticationFailedError
from backend.security.sessions.session_manager import SessionManager
from backend.security.sessions.session_repository import InMemorySessionRepository
from backend.security.sessions.user_session import SessionStatus

T0 = datetime(2026, 11, 14, 8, 0, tzinfo=timezone.utc)
CAJERO, OTRO = "0190a000-0000-7000-8000-000000000001", "0190a000-0000-7000-8000-000000000002"


class _Verifier:
    """Verificador de clave: acepta la clave de cada usuario y registra intentos."""

    def __init__(self) -> None:
        self.claves = {"cajero": ("secreta", CAJERO), "otro": ("ajena", OTRO)}
        self.intentos: list[tuple[str, bool]] = []

    def execute(self, *, username, password, workstation_id="", now=None):
        clave, uid = self.claves.get(username, (None, None))
        ok = clave is not None and password == clave
        self.intentos.append((username, ok))
        if not ok:
            raise AuthenticationFailedError("Usuario o contraseña incorrectos.")
        return uid


class _Credentials:
    def find_by_id(self, user_id):
        nombre = {CAJERO: "cajero", OTRO: "otro"}.get(user_id)
        return SimpleNamespace(username=nombre) if nombre else None


@pytest.fixture
def manager():
    return SessionManager(session_repository=InMemorySessionRepository())


@pytest.fixture
def sesion(manager):
    return manager.create_session(user_id=CAJERO, company_id="c", branch_id="b",
                                  workstation_id="ws", authentication_method="password", now=T0)


@pytest.fixture
def verifier():
    return _Verifier()


@pytest.fixture
def service(manager, verifier):
    return SessionLockService(session_manager=manager, verify_credentials=verifier,
                              credentials_repository=_Credentials(), idle_minutes=lambda: 30)


def test_idle_time_locks_the_session(service, manager, sesion):
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(minutes=29)) \
        is SessionLockState.ACTIVE
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(minutes=30)) \
        is SessionLockState.LOCKED
    assert manager.status(sesion.session_id, now=T0 + timedelta(minutes=30)) \
        is SessionStatus.LOCKED


def test_activity_postpones_the_lock(service, sesion):
    service.record_activity(sesion.session_id, now=T0 + timedelta(minutes=20))
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(minutes=45)) \
        is SessionLockState.ACTIVE
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(minutes=50)) \
        is SessionLockState.LOCKED


def test_the_idle_minutes_are_read_on_every_pass(manager, verifier, sesion):
    minutos = {"v": 30}
    service = SessionLockService(session_manager=manager, verify_credentials=verifier,
                                 credentials_repository=_Credentials(),
                                 idle_minutes=lambda: minutos["v"])
    minutos["v"] = 5
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(minutes=5)) \
        is SessionLockState.LOCKED


def test_manual_lock(service, sesion):
    assert service.lock(sesion.session_id, now=T0) is SessionLockState.LOCKED


def test_only_the_same_user_unlocks(service, sesion, verifier):
    service.lock(sesion.session_id, now=T0)
    fallo = service.unlock(sesion.session_id, password="ajena", now=T0)
    assert not fallo.ok and fallo.state is SessionLockState.LOCKED
    assert verifier.intentos == [("cajero", False)]     # se verifica al dueño de la sesión
    ok = service.unlock(sesion.session_id, password="secreta",
                        now=T0 + timedelta(minutes=1))
    assert ok.ok and ok.state is SessionLockState.ACTIVE
    # desbloquear renueva la actividad
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(minutes=30)) \
        is SessionLockState.ACTIVE


def test_a_wrong_password_keeps_it_locked(service, sesion):
    service.lock(sesion.session_id, now=T0)
    resultado = service.unlock(sesion.session_id, password="mala", now=T0)
    assert not resultado.ok
    assert resultado.state is SessionLockState.LOCKED
    assert resultado.message


def test_the_ttl_is_absolute_and_enforced(service, manager, sesion):
    for minuto in range(0, 8 * 60, 20):
        service.record_activity(sesion.session_id, now=T0 + timedelta(minutes=minuto))
    assert service.evaluate(sesion.session_id, now=T0 + timedelta(hours=8)) \
        is SessionLockState.EXPIRED
    assert manager.get_active_session(sesion.session_id, now=T0 + timedelta(hours=8)) is None


def test_a_locked_session_also_expires(service, manager, sesion):
    service.lock(sesion.session_id, now=T0)
    vencida = T0 + timedelta(hours=8, seconds=1)
    resultado = service.unlock(sesion.session_id, password="secreta", now=vencida)
    assert not resultado.ok and resultado.state is SessionLockState.EXPIRED
    assert manager.status(sesion.session_id, now=vencida) is SessionStatus.EXPIRED


def test_a_revoked_session_reports_expired(service, manager, sesion):
    manager.revoke(sesion.session_id)
    assert service.evaluate(sesion.session_id, now=T0) is SessionLockState.EXPIRED
    assert manager.lock(sesion.session_id, now=T0) is None


def test_unlock_of_an_active_session_is_a_no_op(service, sesion, verifier):
    resultado = service.unlock(sesion.session_id, password="cualquiera", now=T0)
    assert resultado.ok and verifier.intentos == []


def test_lock_and_unlock_are_audited():
    eventos = []
    manager = SessionManager(session_repository=InMemorySessionRepository(),
                             audit_sink=lambda e, p: eventos.append(e))
    s = manager.create_session(user_id=CAJERO, company_id="", branch_id="", workstation_id="",
                               authentication_method="password", now=T0)
    manager.lock(s.session_id, now=T0)
    manager.unlock(s.session_id, now=T0)
    assert eventos == ["USER_SESSION_CREATED", "USER_SESSION_LOCKED", "USER_SESSION_UNLOCKED"]
