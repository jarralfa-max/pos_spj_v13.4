"""SDLC-UI-016: «Cambiar sucursal» cambia la sucursal OPERATIVA de la sesión.

Decisiones del responsable (BACKLOG, 2026-11-02):
- cambia la sucursal de la sesión, pero el anclaje de la estación se conserva;
- exige volver a escribir la contraseña, y si el usuario no tiene acceso a esa
  sucursal se niega;
- se permite con un turno de caja abierto, pero no abre otro turno.

Decisión del responsable (2026-12-08): se acepta sin `APPLICATION_CONTEXT_SWITCH`
con la condición de SDLC-ARQ-SCOPE-001: sólo en estaciones LOGISTICS, BACK_OFFICE
o ADMIN (con las equivalencias del vocabulario local de `workstations`). En POS o
con tipo desconocido/vacío se rechaza en backend y la acción no aparece.

La autorización vive en backend (`SwitchSessionBranchUseCase`), no en el shell:
aquí se prueba primero el caso de uso sobre una base born-clean en memoria y
después el camino real de la ventana de `build_application_window`.
"""
from __future__ import annotations

import importlib
import os
from datetime import datetime, timezone
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from backend.application.configuracion.authorization import (  # noqa: E402
    ConfiguracionAuthorizationPolicy,
)
from backend.application.organization.org_structure_service import OrgStructureService  # noqa: E402
from backend.bootstrap.application_context_builder import ApplicationContextBuilder  # noqa: E402
from backend.bootstrap.health.health_status import HealthReport, HealthStatus  # noqa: E402
from backend.bootstrap.legacy_session_adapter import LegacySessionAdapter  # noqa: E402
from backend.bootstrap.application_context_errors import (  # noqa: E402
    WorkstationSwitchNotAllowedError,
)
from backend.bootstrap.application_context_service import ApplicationContextService  # noqa: E402
from backend.bootstrap.session_branch_switch import (  # noqa: E402
    AUDIT_ACTION,
    STATION_NOT_ALLOWED,
    SwitchSessionBranchUseCase,
)
from backend.bootstrap.terminal_identity import current_terminal_id, register_terminal  # noqa: E402
from backend.domain.organization.branchless_session import (  # noqa: E402
    session_branch_switch_allowed,
)
from backend.infrastructure.db.repositories.settings.installation_branch_repository import (  # noqa: E402
    SqliteInstallationBranchRepository,
)
from backend.security.credentials.password_hasher import BcryptPasswordHasher  # noqa: E402
from backend.security.credentials.password_policy import PasswordPolicy  # noqa: E402
from backend.security.provisioning.installation_repository import SqliteInstallationRepository  # noqa: E402
from backend.security.provisioning.provision_installation_use_case import (  # noqa: E402
    ProvisionInstallationUseCase,
)
from backend.security.provisioning.recovery_code_repository import SqliteRecoveryCodeRepository  # noqa: E402
from backend.shared.ids import new_uuid  # noqa: E402
from frontend.desktop.shell.desktop_shell_window_composition import (  # noqa: E402
    build_application_window,
)
from tests.integration._born_clean_db import make_db  # noqa: E402

PASSWORD = "Correct-Horse-9!"
MIGRACIONES = ("347_permissions_audit_968e0bc", "351_organizational_structure",
               "352_org_outbox_and_branch_profiles", "353_user_role_assignments",
               # registro de terminales: el tipo de la estación decide si se ofrece
               "350_replication_engine", "392_terminal_identity")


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
    dueno = conn.execute("SELECT id FROM usuarios WHERE usuario='dueno'").fetchone()[0]
    svc = OrgStructureService(conn, authorization=ConfiguracionAuthorizationPolicy
                              .permissive_for_tests(), actor=lambda: dueno)
    norte = svc.create_unit(unit_type="REGION", code="NORTE", name="Norte")
    chihuahua = svc.create_branch(code="CHI", name="Chihuahua", parent_id=norte.id)
    sur = svc.create_branch(code="SUR", name="Sur", parent_id=norte.id)
    conn.execute("UPDATE configuraciones SET valor=? WHERE clave='sucursal_instalacion_id'",
                 (centro,))
    conn.commit()
    datos = SimpleNamespace(conn=conn, centro=centro, chihuahua=chihuahua.id, sur=sur.id,
                            dueno=dueno)
    # Las pruebas de alcance/contraseña corren en una estación de oficina, donde el
    # cambio se ofrece (decisión 2026-12-08); las de POS cambian el tipo.
    _tipo_estacion(datos, "BACKOFFICE")
    return datos


def _tipo_estacion(org, tipo: str) -> None:
    """El tipo que Configuración → Estaciones le dio a ESTA terminal."""
    terminal = register_terminal(org.conn, branch_id=org.centro)
    cambiadas = org.conn.execute("UPDATE workstations SET workstation_type=? WHERE id=?",
                                 (tipo, terminal)).rowcount
    org.conn.commit()
    assert cambiadas == 1 and terminal == current_terminal_id(org.conn)


def _gerente(org, *, asignadas=()) -> tuple[str, str]:
    """Gerente con sucursal propia Centro y, opcionalmente, otras asignadas."""
    uid, usuario = new_uuid(), f"gerente-{new_uuid()[-6:]}"
    org.conn.execute(
        "INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id, activo)"
        " VALUES (?,?,?,?,?,?,1)",
        (uid, "Gerente", usuario, BcryptPasswordHasher().hash(PASSWORD), "gerente", org.centro))
    org.conn.execute("CREATE TABLE IF NOT EXISTS usuarios_sucursales"
                     " (usuario_id TEXT, sucursal_id TEXT)")
    for sucursal in asignadas:
        org.conn.execute("INSERT INTO usuarios_sucursales (usuario_id, sucursal_id) VALUES (?,?)",
                         (uid, sucursal))
    org.conn.commit()
    return uid, usuario


def _contexto(org, user_id, rol, username):
    auth = SimpleNamespace(
        credentials=SimpleNamespace(id=user_id, role=rol, branch_id=org.centro,
                                    full_name="Usuario", username=username),
        session=SimpleNamespace(session_id=new_uuid(), workstation_id="ws-1"))
    return ApplicationContextBuilder(org.conn).build(auth)


def _caso(org, user_id) -> SwitchSessionBranchUseCase:
    return ApplicationContextBuilder(org.conn).switch_session_branch_use_case(user_id=user_id)


def _auditoria(org) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in org.conn.execute(
        "SELECT entidad_id, detalles FROM audit_logs WHERE accion=? ORDER BY rowid",
        (AUDIT_ACTION,))]


def _cajas_abiertas(org) -> int:
    tablas = {r[0] for r in org.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return org.conn.execute("SELECT COUNT(*) FROM cash_shifts").fetchone()[0] \
        if "cash_shifts" in tablas else 0


# ── backend ──────────────────────────────────────────────────────────────────
def test_switch_requires_the_password_of_the_session_user(org):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)

    result = _caso(org, uid).execute(context, branch_id=org.chihuahua, password="mala")

    assert not result.ok
    assert result.context is None
    assert "Contraseña incorrecta" in result.message
    assert [(b, "RECHAZADO" in d and "WRONG_PASSWORD" in d) for b, d in _auditoria(org)] \
        == [(org.chihuahua, True)]


def test_switch_is_denied_for_a_branch_outside_the_user_scope(org):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)

    result = _caso(org, uid).execute(context, branch_id=org.sur, password=PASSWORD)

    assert not result.ok
    assert "Sur" in result.message
    assert [(b, "RECHAZADO" in d) for b, d in _auditoria(org)] == [(org.sur, True)]


def test_switch_moves_the_session_but_keeps_the_station_anchor(org):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)
    cajas_antes = _cajas_abiertas(org)

    result = _caso(org, uid).execute(context, branch_id=org.chihuahua, password=PASSWORD)

    assert result.ok, result.message
    assert (result.context.branch_id, result.context.branch_name) == (org.chihuahua, "Chihuahua")
    assert result.context.session_id == context.session_id
    assert result.context.user_id == uid
    # El anclaje de la estación NO cambia (decisión 2026-11-02).
    assert SqliteInstallationBranchRepository(org.conn).get()[0] == org.centro
    # No abre turno de caja.
    assert _cajas_abiertas(org) == cajas_antes
    assert [(b, "APLICADO" in d) for b, d in _auditoria(org)] == [(org.chihuahua, True)]


def test_available_branches_are_the_ones_the_user_reaches_minus_the_current(org):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)

    opciones = _caso(org, uid).available_branches(context)

    assert [(o.id, o.name) for o in opciones] == [(org.chihuahua, "Chihuahua")]


def test_a_single_branch_user_has_nothing_to_switch_to(org):
    uid, usuario = _gerente(org)
    context = _contexto(org, uid, "gerente", usuario)
    assert _caso(org, uid).available_branches(context) == ()


# ── shell ────────────────────────────────────────────────────────────────────
@pytest.fixture
def ventanas():
    abiertas = []
    yield abiertas
    for window in abiertas:
        if window.service_supervisor is not None:
            window.service_supervisor.stop_all()
        window.deleteLater()


def _ventana(org, ventanas, uid, usuario):
    context = _contexto(org, uid, "gerente", usuario)
    session = LegacySessionAdapter(context)
    window = build_application_window(
        context=context, connection=org.conn, session_context=session,
        health_report=HealthReport(overall_status=HealthStatus.HEALTHY, checks=(),
                                   generated_at=datetime.now(timezone.utc)))
    ventanas.append(window)
    return window, session


def test_switch_branch_action_is_in_file_and_user_menus(app, org, ventanas):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    window, _session = _ventana(org, ventanas, uid, usuario)
    bar = window.top_bar
    assert bar.switch_branch_action.text() == "Cambiar sucursal"
    assert bar.switch_branch_action in bar.file_menu.actions()
    assert bar.switch_branch_action in bar.user_menu.actions()
    assert bar.switch_branch_action.isEnabled()


def test_switch_branch_action_is_disabled_without_another_branch(app, org, ventanas):
    uid, usuario = _gerente(org)
    window, _session = _ventana(org, ventanas, uid, usuario)
    assert not window.top_bar.switch_branch_action.isEnabled()


def test_switching_from_the_shell_moves_session_router_and_bars(app, org, ventanas):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    window, session = _ventana(org, ventanas, uid, usuario)
    switcher = window.branch_switcher

    ok, _mensaje = switcher.submit(org.chihuahua, "mala")
    assert not ok
    assert session.active_branch_id == org.centro

    ok, mensaje = switcher.submit(org.chihuahua, PASSWORD)
    assert ok, mensaje
    assert session.active_branch_id == org.chihuahua
    assert window.router.current_context.branch_id == org.chihuahua
    assert "Chihuahua" in window.top_bar._context_label.text()
    assert "Chihuahua" in window.status_bar._workstation_label.text()
    assert SqliteInstallationBranchRepository(org.conn).get()[0] == org.centro


def test_switch_dialog_is_institutional_and_only_collects_the_two_values(app):
    from frontend.desktop.components.branding import BrandLabel
    from frontend.desktop.shell.application_shell.switch_branch_dialog import SwitchBranchDialog

    dialog = SwitchBranchDialog(user_name="Gerente", current_branch="Centro",
                                branch_options=[("b-2", "Chihuahua")])
    try:
        assert dialog.findChildren(BrandLabel)
        pedidos: list[tuple] = []
        dialog.switch_requested.connect(lambda b, p: pedidos.append((b, p)))
        dialog.branch.set_current_id("b-2")
        dialog.password_input.setText("clave")
        dialog.switch_button.click()
        assert pedidos == [("b-2", "clave")]
        dialog.show_error("Contraseña incorrecta.")
        assert dialog.password_input.value() == ""
        assert dialog.error_label.text() == "Contraseña incorrecta."
    finally:
        dialog.deleteLater()


# ── decisión 2026-12-08: sólo LOGISTICS / BACK_OFFICE / ADMIN, nunca POS ─────
# Vocabulario del enrolamiento (ARQ-SCOPE-001) y su equivalente en `workstations`,
# cuyo CHECK sólo admite el vocabulario local.
ENROLAMIENTO = ("LOGISTICS", "BACK_OFFICE", "ADMIN")
PERMITIDOS = ("BACKOFFICE", "ADMINISTRATION", "DELIVERY_COORDINATION")
RECHAZADOS = ("POS", "WAREHOUSE", "RECEIVING", "PRODUCTION", "PROCESSING",
              "CUSTOMER_SERVICE", "MOBILE", "KIOSK_FUTURE")


def test_domain_rule_table():
    for tipo in ENROLAMIENTO + PERMITIDOS + tuple(t.lower() for t in PERMITIDOS):
        assert session_branch_switch_allowed(tipo), tipo
    for tipo in RECHAZADOS + ("OTRO", "", "   ", None):
        assert not session_branch_switch_allowed(tipo), tipo


def test_pos_station_rejects_the_switch_before_asking_the_password(org):
    _tipo_estacion(org, "POS")
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)
    caso = _caso(org, uid)

    assert not caso.switch_offered()
    assert caso.available_branches(context) == ()
    # Ni con la contraseña correcta ni con una mala: el motivo es la estación.
    for clave in (PASSWORD, "mala"):
        result = caso.execute(context, branch_id=org.chihuahua, password=clave)
        assert not result.ok
        assert result.context is None
        assert "punto de venta" in result.message
    assert [(b, "RECHAZADO" in d and STATION_NOT_ALLOWED in d) for b, d in _auditoria(org)] \
        == [(org.chihuahua, True), (org.chihuahua, True)]
    assert SqliteInstallationBranchRepository(org.conn).get()[0] == org.centro


@pytest.mark.parametrize("tipo", PERMITIDOS)
def test_each_allowed_station_type_accepts_the_switch(org, tipo):
    _tipo_estacion(org, tipo)
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)
    caso = _caso(org, uid)

    assert caso.switch_offered()
    result = caso.execute(context, branch_id=org.chihuahua, password=PASSWORD)

    assert result.ok, result.message
    assert result.context.branch_id == org.chihuahua
    assert [(b, "APLICADO" in d) for b, d in _auditoria(org)] == [(org.chihuahua, True)]


@pytest.mark.parametrize("tipo", [t for t in RECHAZADOS if t != "POS"])
def test_other_station_types_are_rejected(org, tipo):
    _tipo_estacion(org, tipo)
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)

    result = _caso(org, uid).execute(context, branch_id=org.chihuahua, password=PASSWORD)

    assert not result.ok
    assert [(b, STATION_NOT_ALLOWED in d) for b, d in _auditoria(org)] == [(org.chihuahua, True)]


def test_station_without_registered_type_is_rejected(org):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)
    # La terminal conserva su id, pero ya no hay fila en `workstations`: sin tipo.
    org.conn.execute("DELETE FROM workstations WHERE id=?", (current_terminal_id(org.conn),))
    org.conn.commit()
    caso = _caso(org, uid)

    assert not caso.switch_offered()
    result = caso.execute(context, branch_id=org.chihuahua, password=PASSWORD)

    assert not result.ok
    assert [(b, STATION_NOT_ALLOWED in d) for b, d in _auditoria(org)] == [(org.chihuahua, True)]


def test_service_fails_closed_without_a_readable_station_type(org):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    context = _contexto(org, uid, "gerente", usuario)

    def roto():
        raise RuntimeError("sin base")

    for loader in (None, roto, lambda: "POS", lambda: "", lambda: "OTRO"):
        service = ApplicationContextService(
            branch_resolver=lambda b: None, permissions_loader=lambda u, b: frozenset(),
            feature_flags_loader=lambda b: {}, site_access_checker=lambda u, b: True,
            station_type_loader=loader)
        assert not service.session_branch_switch_allowed()
        with pytest.raises(WorkstationSwitchNotAllowedError):
            service.switch_session_branch(context, branch_id=org.chihuahua)


def test_switch_branch_action_is_hidden_on_a_pos_station(app, org, ventanas):
    _tipo_estacion(org, "POS")
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    window, session = _ventana(org, ventanas, uid, usuario)
    action = window.top_bar.switch_branch_action

    assert not action.isVisible()
    assert not action.isEnabled()
    # Sigue registrada en ambos menús, pero oculta en los dos (una sola QAction).
    for menu in (window.top_bar.file_menu, window.top_bar.user_menu):
        assert [a for a in menu.actions() if a.isVisible() and a.text() == "Cambiar sucursal"] \
            == []
    ok, mensaje = window.branch_switcher.submit(org.chihuahua, PASSWORD)
    assert not ok and "punto de venta" in mensaje
    assert session.active_branch_id == org.centro


def test_switch_branch_action_is_visible_on_an_office_station(app, org, ventanas):
    uid, usuario = _gerente(org, asignadas=(org.chihuahua,))
    window, _session = _ventana(org, ventanas, uid, usuario)
    action = window.top_bar.switch_branch_action
    assert action.isVisible() and action.isEnabled()
