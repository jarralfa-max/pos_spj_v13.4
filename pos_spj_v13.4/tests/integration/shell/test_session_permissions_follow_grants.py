"""SDLC-ARQ-SESS-001: menú y router siguen los permisos VIGENTES de la sesión.

Antes la revocación llegaba a los módulos (`LegacySessionAdapter` +
`SessionGrantRefresher`, PER-08) pero el router y la barra lateral guardaban el
contexto del inicio de sesión: el usuario seguía viendo la entrada del menú y
abriendo la pantalla hasta volver a iniciar sesión. Aquí se recorre el camino
real: ventana de `build_application_window`, adaptador con refrescador, y una
revocación escrita en la base como la escribe la administración de roles.

También la prueba §15 T5: login A → logout → login B por el coordinador real;
B no hereda permisos, roles ni sucursal de A.
"""
from __future__ import annotations

import importlib
import os
from datetime import datetime, timezone
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QApplication, QDialog  # noqa: E402

from backend.application.configuracion.permissions import ConfiguracionPermissions  # noqa: E402
from backend.application.security.session_grant_refresh import SessionGrantRefresher  # noqa: E402
from backend.bootstrap.application_context_builder import ApplicationContextBuilder  # noqa: E402
from backend.bootstrap.composition_root import CompositionRoot  # noqa: E402
from backend.bootstrap.health.health_status import HealthReport, HealthStatus  # noqa: E402
from backend.bootstrap.legacy_session_adapter import LegacySessionAdapter  # noqa: E402
from backend.bootstrap.wiring.security_wiring import SecurityModuleProvider  # noqa: E402
from backend.bootstrap.wiring.shared_wiring import SharedModuleProvider  # noqa: E402
from backend.infrastructure.db.repositories.security.grant_version_repository import (  # noqa: E402
    SqliteGrantVersionRepository,
)
from backend.security.credentials.password_hasher import BcryptPasswordHasher  # noqa: E402
from backend.security.credentials.password_policy import PasswordPolicy  # noqa: E402
from backend.security.provisioning.installation_repository import SqliteInstallationRepository  # noqa: E402
from backend.security.provisioning.provision_installation_use_case import (  # noqa: E402
    ProvisionInstallationUseCase,
)
from backend.security.provisioning.recovery_code_repository import SqliteRecoveryCodeRepository  # noqa: E402
from backend.shared.ids import new_uuid  # noqa: E402
from frontend.desktop.auth.login_window import LoginWindow  # noqa: E402
from frontend.desktop.components.dialogs import MessageDialog  # noqa: E402
from frontend.desktop.modules.configuracion.shell_registration import (  # noqa: E402
    CONFIGURACION_ROUTE_ID,
)
from frontend.desktop.modules.hr.shell_registration import HR_ROUTE_ID  # noqa: E402
from frontend.desktop.shell.desktop_shell_authentication_composition import (  # noqa: E402
    build_authentication_coordinator,
)
from frontend.desktop.shell.desktop_shell_window_composition import (  # noqa: E402
    build_application_window,
)
from frontend.desktop.shell.router.errors import NavigationPermissionDeniedError  # noqa: E402
from tests.integration._born_clean_db import make_db  # noqa: E402

MIGRACIONES = ("347_permissions_audit_968e0bc", "351_organizational_structure",
               "352_org_outbox_and_branch_profiles", "353_user_role_assignments")
PASSWORD = "Correct-Horse-9!"
GERENTE_PASSWORD = "Gerente-Seguro-7!"
_HEALTHY = HealthReport(overall_status=HealthStatus.HEALTHY, checks=(),
                        generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
_PERMISOS_GERENTE = (ConfiguracionPermissions.GENERAL_VIEW, "RRHH.ver")


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def org():
    conn = make_db()
    for nombre in MIGRACIONES:
        importlib.import_module(f"migrations.standalone.{nombre}").run(conn)
    ProvisionInstallationUseCase(
        conn, installation_repository=SqliteInstallationRepository(conn),
        recovery_code_repository=SqliteRecoveryCodeRepository(conn),
        password_hasher=BcryptPasswordHasher(), password_policy=PasswordPolicy(),
    ).execute(company_name="SPJ", company_rfc="SPJ010101AAA", branch_name="Centro",
              branch_address="x", workstation_name="Caja 1", owner_username="dueno",
              owner_password=PASSWORD, owner_full_name="Dueño",
              owner_recovery_contact="d@example.com",
              now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    conn.commit()
    centro = conn.execute("SELECT initial_branch_id FROM installation").fetchone()[0]
    conn.execute("UPDATE configuraciones SET valor=? WHERE clave='sucursal_instalacion_id'",
                 (centro,))
    conn.commit()
    return SimpleNamespace(conn=conn, centro=centro)


def _gerente(org) -> str:
    """Usuario con Configuración y RR. HH. en su sucursal; contraseña real."""
    rol_id, uid = new_uuid(), new_uuid()
    org.conn.execute("INSERT INTO roles (id, nombre) VALUES (?, 't_gerente')", (rol_id,))
    for permiso in _PERMISOS_GERENTE:
        modulo, accion = permiso.split(".", 1)
        org.conn.execute(
            "INSERT OR IGNORE INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
            " VALUES (?,?,?,?,1)", (new_uuid(), rol_id, modulo, accion))
    org.conn.execute(
        "INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id, activo)"
        " VALUES (?,?,?,?,?,?,1)",
        (uid, "Gerente", "gerente", BcryptPasswordHasher().hash(GERENTE_PASSWORD),
         "t_gerente", org.centro))
    org.conn.commit()
    return uid


def _revocar_rrhh(org) -> None:
    """Como lo hace la administración de roles: quita la concesión y sube la versión."""
    org.conn.execute(
        "DELETE FROM rol_permisos WHERE modulo='RRHH' AND accion='ver'"
        " AND rol_id=(SELECT id FROM roles WHERE nombre='t_gerente')")
    SqliteGrantVersionRepository(org.conn).bump()
    org.conn.commit()


def _ventana(org, user_id, rol):
    auth = SimpleNamespace(
        credentials=SimpleNamespace(id=user_id, role=rol, branch_id=org.centro,
                                    full_name="Gerente", username="gerente"),
        session=SimpleNamespace(session_id=new_uuid(), workstation_id="ws-1"))
    context = ApplicationContextBuilder(org.conn).build(auth)
    session = LegacySessionAdapter(
        context, grant_refresher=SessionGrantRefresher(org.conn, interval=0))
    window = build_application_window(context=context, connection=org.conn,
                                      session_context=session, health_report=_HEALTHY)
    return window, session


def _rutas(window) -> set[str]:
    return {item.route_id for item in window.sidebar._all_items}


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


def test_a_revoked_permission_leaves_the_menu_and_the_router(app, org, avisos, ventanas):
    window, session = _ventana(org, _gerente(org), "t_gerente")
    ventanas.append(window)
    assert HR_ROUTE_ID in _rutas(window)

    _revocar_rrhh(org)
    window.session_follower.sync()

    assert not session.tiene_permiso("RRHH.ver")
    assert HR_ROUTE_ID not in _rutas(window)
    assert CONFIGURACION_ROUTE_ID in _rutas(window)
    with pytest.raises(NavigationPermissionDeniedError):
        window.navigate(HR_ROUTE_ID)


def test_the_router_denies_even_before_the_menu_catches_up(app, org, avisos, ventanas):
    """La guarda de rutas no espera a la pasada periódica del menú."""
    window, _session = _ventana(org, _gerente(org), "t_gerente")
    ventanas.append(window)
    window.navigate(HR_ROUTE_ID)          # carga el módulo y registra su vista

    _revocar_rrhh(org)

    assert not window.router.current_route_still_allowed()
    with pytest.raises(NavigationPermissionDeniedError):
        window.router.navigate(HR_ROUTE_ID)


def test_a_stale_menu_click_is_reported_not_raised(app, org, avisos, ventanas):
    """Clic en una entrada revocada antes de que el menú se ponga al día: el
    slot del menú no deja escapar la denegación (sería el diálogo de error
    inesperado del manejador global)."""
    window, _session = _ventana(org, _gerente(org), "t_gerente")
    ventanas.append(window)
    window.navigate(HR_ROUTE_ID)
    window.navigate(CONFIGURACION_ROUTE_ID)
    _revocar_rrhh(org)
    window.session_follower._applied = None   # simula la pasada aún pendiente
    window.session_follower._busy = True

    window.sidebar.item_activated.emit(HR_ROUTE_ID)

    assert window.router.current_route_id == CONFIGURACION_ROUTE_ID
    assert any("RRHH" in aviso for aviso in avisos)


def test_the_screen_on_display_is_left_when_its_permission_is_revoked(app, org, avisos, ventanas):
    window, _session = _ventana(org, _gerente(org), "t_gerente")
    ventanas.append(window)
    window.navigate(HR_ROUTE_ID)
    assert window.router.current_route_id == HR_ROUTE_ID

    _revocar_rrhh(org)
    window.session_follower.sync()

    assert window.router.current_route_id != HR_ROUTE_ID
    assert window.router.current_route_still_allowed()


def test_a_deactivated_account_loses_menu_router_and_session(app, org, avisos, ventanas):
    uid = _gerente(org)
    window, session = _ventana(org, uid, "t_gerente")
    ventanas.append(window)
    cierres: list[bool] = []
    window.logout_requested.connect(lambda: cierres.append(True))

    org.conn.execute("UPDATE usuarios SET activo=0 WHERE id=?", (uid,))
    SqliteGrantVersionRepository(org.conn).bump()
    org.conn.commit()
    window.session_follower.sync()

    assert not session.is_active
    assert _rutas(window) == set()
    with pytest.raises(NavigationPermissionDeniedError):
        window.router.navigate(CONFIGURACION_ROUTE_ID)
    assert cierres == [True]


def test_nothing_changes_while_the_grants_stay_the_same(app, org, avisos, ventanas):
    """Una pasada sin cambios no toca el contexto (no tira vistas en caché)."""
    window, _session = _ventana(org, _gerente(org), "t_gerente")
    ventanas.append(window)
    antes = window.router.current_context
    SqliteGrantVersionRepository(org.conn).bump()   # otra persona, otro rol
    org.conn.commit()
    window.session_follower.sync()
    assert window.router.current_context is antes


# --- §15 T5: dos usuarios secuenciales -----------------------------------------

def test_two_sequential_users_do_not_inherit_each_other(app, org, avisos, ventanas,
                                                        tmp_path, monkeypatch):
    """Caracterización (pasaba antes del arreglo): cada login construye su ventana
    y su adaptador. Se fija para que nadie reutilice el shell entre sesiones."""
    monkeypatch.setenv("SPJ_APP_DATA_DIR", str(tmp_path / "app_data"))
    _gerente(org)
    container = CompositionRoot([SharedModuleProvider(), SecurityModuleProvider()]).build()
    turnos = iter((("dueno", PASSWORD), ("gerente", GERENTE_PASSWORD)))

    def _autofill(login_window: LoginWindow) -> int:
        usuario, clave = next(turnos)
        login_window._username_input.setText(usuario)
        login_window._password_input.setText(clave)
        login_window._on_login()
        return QDialog.Accepted if login_window.authentication_result else QDialog.Rejected

    monkeypatch.setattr(LoginWindow, "exec_", _autofill)
    sesiones: list = []

    def _on_authenticated(context) -> None:
        session = LegacySessionAdapter(
            context, grant_refresher=SessionGrantRefresher(org.conn, interval=0))
        window = build_application_window(context=context, connection=org.conn,
                                          session_context=session, health_report=_HEALTHY)
        ventanas.append(window)
        sesiones.append((context, session, window))

    coordinator = build_authentication_coordinator(
        connection=org.conn, container=container, on_authenticated=_on_authenticated,
        workstation_id="ws-1")
    assert coordinator.run() is True
    ctx_a, session_a, window_a = sesiones[0]
    assert ctx_a.is_admin()

    coordinator.logout(ctx_a.session_id)
    window_a.service_supervisor.stop_all()
    assert coordinator.run() is True
    ctx_b, session_b, window_b = sesiones[1]

    assert window_b is not window_a and session_b is not session_a
    assert ctx_b.session_id != ctx_a.session_id
    assert ctx_b.user_id != ctx_a.user_id
    assert not ctx_b.is_admin()
    assert not session_b.es_admin
    assert window_b.router.current_context.user_id == ctx_b.user_id
    assert not window_b.router.current_context.is_admin()
    assert session_b.tiene_permiso("RRHH.ver")
    assert not session_b.tiene_permiso("FINANZAS.ver")
    assert _rutas(window_b) == _rutas(window_b) & _rutas(window_a)
    assert _rutas(window_b) < _rutas(window_a)
    with pytest.raises(NavigationPermissionDeniedError):
        window_b.navigate("finance.workspace")


# --- Decisión del responsable 2026-11-20 (1): cierre automático ------------------

def test_losing_every_module_closes_the_session_with_a_clear_message(app, org, avisos, ventanas):
    window, session = _ventana(org, _gerente(org), "t_gerente")
    ventanas.append(window)
    cierres: list[bool] = []
    window.logout_requested.connect(lambda: cierres.append(True))
    window.navigate(HR_ROUTE_ID)

    org.conn.execute("DELETE FROM rol_permisos WHERE rol_id=(SELECT id FROM roles"
                     " WHERE nombre='t_gerente')")
    SqliteGrantVersionRepository(org.conn).bump()
    org.conn.commit()
    window.session_follower.sync()

    assert cierres == [True]
    assert any("ya no tiene módulos" in aviso and "cerrará la sesión" in aviso
               for aviso in avisos)
    window.session_follower.sync()          # una sola vez, aunque se repita la pasada
    assert cierres == [True]


def test_a_deactivated_account_is_told_why_the_session_closes(app, org, avisos, ventanas):
    uid = _gerente(org)
    window, _session = _ventana(org, uid, "t_gerente")
    ventanas.append(window)
    cierres: list[bool] = []
    window.logout_requested.connect(lambda: cierres.append(True))

    org.conn.execute("UPDATE usuarios SET activo=0 WHERE id=?", (uid,))
    SqliteGrantVersionRepository(org.conn).bump()
    org.conn.commit()
    window.session_follower.sync()

    assert cierres == [True]
    assert any("ya no está activa" in aviso for aviso in avisos)
