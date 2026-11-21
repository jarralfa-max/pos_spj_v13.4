"""SDLC-ARQ-SESS-002: «Bloquear sesión», bloqueo por inactividad y vencimiento en el shell.

Ventana real de `build_application_window`, `SessionManager` real y el verificador
de clave del login sobre una base born-clean en memoria. Ningún `exec_()` modal ni
temporizador real: se llama a `check()` y se fabrica la antigüedad de la sesión.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt5")

from PyQt5.QtCore import QEvent, Qt  # noqa: E402
from PyQt5.QtGui import QKeyEvent  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from backend.application.security.session_lock import build_session_lock_service  # noqa: E402
from backend.bootstrap.application_context_builder import ApplicationContextBuilder  # noqa: E402
from backend.bootstrap.health.health_status import HealthReport, HealthStatus  # noqa: E402
from backend.bootstrap.legacy_session_adapter import LegacySessionAdapter  # noqa: E402
from backend.security.credentials.password_hasher import BcryptPasswordHasher  # noqa: E402
from backend.security.credentials.password_policy import PasswordPolicy  # noqa: E402
from backend.security.provisioning.installation_repository import SqliteInstallationRepository  # noqa: E402
from backend.security.provisioning.provision_installation_use_case import (  # noqa: E402
    ProvisionInstallationUseCase,
)
from backend.security.provisioning.recovery_code_repository import SqliteRecoveryCodeRepository  # noqa: E402
from backend.security.sessions.session_manager import SessionManager  # noqa: E402
from backend.security.sessions.session_repository import InMemorySessionRepository  # noqa: E402
from backend.security.sessions.user_session import SessionStatus  # noqa: E402
from frontend.desktop.components.dialogs import MessageDialog  # noqa: E402
from frontend.desktop.shell.desktop_shell_window_composition import (  # noqa: E402
    build_application_window,
)
from tests.integration._born_clean_db import make_db  # noqa: E402

PASSWORD = "Correct-Horse-9!"
_HEALTHY = HealthReport(overall_status=HealthStatus.HEALTHY, checks=(),
                        generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def org():
    conn = make_db()
    ProvisionInstallationUseCase(
        conn, installation_repository=SqliteInstallationRepository(conn),
        recovery_code_repository=SqliteRecoveryCodeRepository(conn),
        password_hasher=BcryptPasswordHasher(), password_policy=PasswordPolicy(),
    ).execute(company_name="SPJ", branch_name="Centro", workstation_name="Caja 1",
              owner_username="dueno", owner_password=PASSWORD, owner_full_name="Dueño",
              now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    conn.commit()
    centro = conn.execute("SELECT initial_branch_id FROM installation").fetchone()[0]
    conn.execute("UPDATE configuraciones SET valor=? WHERE clave='sucursal_instalacion_id'",
                 (centro,))
    conn.commit()
    dueno = conn.execute("SELECT id FROM usuarios WHERE usuario='dueno'").fetchone()[0]
    return SimpleNamespace(conn=conn, centro=centro, dueno=dueno)


@pytest.fixture
def avisos(monkeypatch):
    registro: list[str] = []
    for nombre in ("information", "warning"):
        monkeypatch.setattr(MessageDialog, nombre,
                            staticmethod(lambda _p, _t, texto: registro.append(texto)))
    return registro


@pytest.fixture
def ventanas():
    abiertas = []
    yield abiertas
    for window in abiertas:
        if window.service_supervisor is not None:
            window.service_supervisor.stop_all()
        window.deleteLater()


def _ventana(org, ventanas, *, age=timedelta(0)):
    manager = SessionManager(session_repository=InMemorySessionRepository())
    session = manager.create_session(
        user_id=org.dueno, company_id="", branch_id=org.centro, workstation_id="ws-1",
        authentication_method="password", now=datetime.now(timezone.utc) - age)
    auth = SimpleNamespace(
        credentials=SimpleNamespace(id=org.dueno, role="system_owner", branch_id=org.centro,
                                    full_name="Dueño", username="dueno"),
        session=session)
    context = ApplicationContextBuilder(org.conn).build(auth)
    window = build_application_window(
        context=context, connection=org.conn, session_context=LegacySessionAdapter(context),
        health_report=_HEALTHY,
        session_lock_service=build_session_lock_service(org.conn, session_manager=manager))
    ventanas.append(window)
    cierres: list[bool] = []
    window.logout_requested.connect(lambda: cierres.append(True))
    return window, manager, session, cierres


def test_lock_action_is_in_both_menus(app, org, ventanas):
    window, *_ = _ventana(org, ventanas)
    bar = window.top_bar
    assert bar.lock_action in bar.file_menu.actions()
    assert bar.lock_action in bar.user_menu.actions()
    assert bar.lock_action.isEnabled()
    assert bar.lock_action.text() == "Bloquear sesión"


def test_lock_hides_the_screen_and_escape_does_not_release_it(app, org, ventanas):
    window, manager, session, cierres = _ventana(org, ventanas)
    window.top_bar.lock_action.trigger()

    lock = window.session_lock
    assert lock.is_locked
    assert manager.status(session.session_id) is SessionStatus.LOCKED
    assert window.centralWidget().isHidden()
    dialog = lock.dialog
    QApplication.sendEvent(dialog, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    dialog.reject()
    dialog.close()
    assert lock.is_locked and lock.dialog is dialog
    assert cierres == []


def test_only_the_session_users_password_unlocks(app, org, ventanas):
    window, manager, session, _cierres = _ventana(org, ventanas)
    window.session_lock.lock_now()

    assert window.session_lock.try_unlock("otra-cosa") is False
    assert window.session_lock.is_locked
    assert window.session_lock.dialog.error_label.text()

    assert window.session_lock.try_unlock(PASSWORD) is True
    assert not window.session_lock.is_locked
    assert not window.centralWidget().isHidden()
    assert manager.status(session.session_id) is SessionStatus.ACTIVE


def test_idle_time_locks_on_the_next_check(app, org, ventanas):
    window, manager, session, _ = _ventana(org, ventanas, age=timedelta(minutes=31))
    window.session_lock.check()
    assert window.session_lock.is_locked
    assert manager.status(session.session_id) is SessionStatus.LOCKED


def test_recent_activity_keeps_it_open(app, org, ventanas):
    window, _manager, _session, _ = _ventana(org, ventanas, age=timedelta(minutes=10))
    window.session_lock.check()
    assert not window.session_lock.is_locked


def test_an_expired_session_goes_back_to_login(app, org, ventanas, avisos):
    window, manager, session, cierres = _ventana(org, ventanas, age=timedelta(hours=8, minutes=1))
    window.session_lock.check()
    assert cierres == [True]
    assert not window.session_lock.is_locked
    assert manager.status(session.session_id) is SessionStatus.EXPIRED
    assert any("venci" in aviso or "límite" in aviso for aviso in avisos)


def test_logout_from_the_lock_screen(app, org, ventanas):
    window, _manager, _session, cierres = _ventana(org, ventanas)
    window.session_lock.lock_now()
    window.session_lock.dialog.logout_button.click()
    assert cierres == [True]
    assert not window.session_lock.is_locked


def test_stopping_the_services_releases_the_lock_screen(app, org, ventanas):
    window, *_ = _ventana(org, ventanas)
    window.session_lock.lock_now()
    window.service_supervisor.stop_all()
    assert not window.session_lock.is_locked
    assert not window.session_lock.is_active


def test_without_a_lock_service_the_action_is_disabled(app, org, ventanas):
    auth = SimpleNamespace(
        credentials=SimpleNamespace(id=org.dueno, role="system_owner", branch_id=org.centro,
                                    full_name="Dueño", username="dueno"),
        session=SimpleNamespace(session_id="s", workstation_id="ws-1"))
    context = ApplicationContextBuilder(org.conn).build(auth)
    window = build_application_window(context=context, connection=org.conn,
                                      session_context=LegacySessionAdapter(context),
                                      health_report=_HEALTHY)
    ventanas.append(window)
    assert window.session_lock is None
    assert not window.top_bar.lock_action.isEnabled()


def test_failed_unlocks_count_for_the_account_lockout(app, org, ventanas):
    """Decisión del responsable 2026-11-20 (4): los intentos fallidos al
    desbloquear cuentan para el bloqueo de cuenta, igual que en el login."""
    from backend.security.authentication.verify_authorizer_credentials_use_case import (
        build_authorizer_credentials_verifier,
    )
    from backend.security.sessions.errors import AccountLockedError

    window, manager, session, _ = _ventana(org, ventanas)
    window.session_lock.lock_now()
    limite = PasswordPolicy().failed_attempt_limit
    for _ in range(limite):
        assert window.session_lock.try_unlock("no-es-la-clave") is False

    assert window.session_lock.try_unlock(PASSWORD) is False      # cuenta bloqueada
    assert window.session_lock.is_locked
    assert manager.status(session.session_id) is SessionStatus.LOCKED
    with pytest.raises(AccountLockedError):
        build_authorizer_credentials_verifier(org.conn).execute(username="dueno",
                                                                password=PASSWORD)
