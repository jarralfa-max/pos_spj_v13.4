"""SDLC-ARQ-SCOPE-001 (decisión del responsable 2026-12-01): sesión sin sucursal.

Sólo usuarios con alcance corporativo o transversal y sólo en estaciones
LOGISTICS, BACK_OFFICE o ADMIN; módulos transversales (Configuración sólo para
administradores), nunca Caja ni Punto de Venta; el anclaje de la estación no
cambia; Logística exige origen/destino explícitos y dentro del alcance.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.application.logistics.authorization import (
    LogisticsAuthorizationPolicy,
    LogisticsPermissionDeniedError,
)
from backend.application.logistics.composition import SessionLogisticsPermissionChecker
from backend.bootstrap.application_context_builder import ApplicationContextBuilder
from backend.bootstrap.application_context_errors import (
    SiteAccessDeniedError,
    StationNotAnchoredError,
)
from backend.bootstrap.terminal_identity import register_terminal
from backend.domain.organization.branchless_session import (
    BranchRequiredError,
    branchless_session_allowed,
    module_allowed_without_branch,
)
from backend.shared.ids import new_uuid
from tests.integration.configuracion import _reanchor_support as s

TRANSVERSALES = ("logistics", "transfers", "orders_delivery", "purchasing", "inventory",
                 "business_intelligence", "finance")


@pytest.fixture(scope="module")
def template():
    conn = s.build_template()
    yield conn
    conn.close()


@pytest.fixture
def conn(template):
    copia = s.copy_of(template)
    yield copia
    copia.close()


def _estacion(conn, tipo: str) -> str:
    """La terminal de esta base registrada con su tipo (Configuración → Estaciones)."""
    sitio = s.ancla(conn) or s.sucursal(conn, "Sitio")
    register_terminal(conn, branch_id=sitio, workstation_type=tipo)
    conn.commit()
    return sitio


def _transversal(conn, *sucursales: str) -> str:
    rol = new_uuid()
    conn.execute("INSERT INTO roles (id, nombre) VALUES (?, 'logistica')", (rol,))
    uid = s.usuario(conn, "logistica", sucursales[0])
    # La base born-clean de estas pruebas no trae la tabla legacy de asignaciones.
    conn.execute("CREATE TABLE IF NOT EXISTS usuarios_sucursales"
                 " (usuario_id TEXT NOT NULL, sucursal_id TEXT NOT NULL)")
    for sid in sucursales[1:]:
        conn.execute("INSERT INTO usuarios_sucursales (usuario_id, sucursal_id) VALUES (?,?)",
                     (uid, sid))
    conn.commit()
    return uid


def test_policy_table():
    for tipo in ("LOGISTICS", "BACK_OFFICE", "ADMIN", "BACKOFFICE", "ADMINISTRATION"):
        assert branchless_session_allowed(tipo, transversal=True)
    for tipo in ("POS", "WAREHOUSE", "PRODUCTION", "KIOSK", ""):
        assert not branchless_session_allowed(tipo, transversal=True)
    assert not branchless_session_allowed("LOGISTICS", transversal=False)
    for modulo in TRANSVERSALES:
        assert module_allowed_without_branch(modulo, is_admin=False)
    for modulo in ("sales_pos", "cash_register", "hr", "products", "pricing"):
        assert not module_allowed_without_branch(modulo, is_admin=True)
    assert module_allowed_without_branch("configuracion", is_admin=True)
    assert not module_allowed_without_branch("configuracion", is_admin=False)


def test_corporate_user_on_back_office_station_without_anchor_chooses_branchless(conn):
    _estacion(conn, "BACKOFFICE")
    s.quitar_ancla(conn)
    dueno = s.usuario(conn, "system_owner", None)
    # Fase C (2026-12-01): sin elegirla, no se abre sin sucursal (nunca por omisión).
    reparacion = ApplicationContextBuilder(conn).build(s.login(dueno, "system_owner", None))
    assert not reparacion.branchless
    ctx = ApplicationContextBuilder(conn).build(s.login(dueno, "system_owner", None),
                                                branchless=True)
    assert ctx.branchless and ctx.branch_id == ""
    for modulo in TRANSVERSALES + ("configuracion",):
        assert ctx.site_allows_module(modulo), modulo
    assert not ctx.site_allows_module("sales_pos")
    assert not ctx.site_allows_module("cash_register")
    assert s.ancla(conn) is None          # no ancla la estación en silencio


def test_never_on_a_pos_station(conn):
    _estacion(conn, "POS")
    s.quitar_ancla(conn)
    dueno = s.usuario(conn, "system_owner", None)
    ctx = ApplicationContextBuilder(conn).build(s.login(dueno, "system_owner", None))
    assert not ctx.branchless                       # sigue la sesión de reparación (TERM-002)
    assert not ctx.site_allows_module("logistics")
    with pytest.raises(SiteAccessDeniedError):
        ApplicationContextBuilder(conn).build(s.login(dueno, "system_owner", None),
                                              branchless=True)


def test_transversal_user_asks_for_branchless_and_anchor_is_kept(conn):
    sitio = _estacion(conn, "DELIVERY_COORDINATION")
    otra = s.sucursal(conn, "Norte")
    usuario = _transversal(conn, sitio, otra)
    ctx = ApplicationContextBuilder(conn).build(s.login(usuario, "logistica", sitio),
                                                branchless=True)
    assert ctx.branchless and ctx.branch_id == ""
    assert {sitio, otra} <= set(ctx.assigned_branch_ids)
    assert ctx.site_allows_module("logistics")
    assert not ctx.site_allows_module("configuracion")   # no es administrador
    assert s.ancla(conn) == sitio


def test_single_site_user_cannot_open_branchless_session(conn):
    sitio = _estacion(conn, "LOGISTICS")
    cajero = s.usuario(conn, "logistica", sitio)
    with pytest.raises(SiteAccessDeniedError):
        ApplicationContextBuilder(conn).build(s.login(cajero, "logistica", sitio),
                                              branchless=True)
    s.quitar_ancla(conn)
    with pytest.raises(StationNotAnchoredError):
        ApplicationContextBuilder(conn).build(s.login(cajero, "logistica", sitio))


def _sesion(**extra):
    base = dict(is_active=True, user_id="u1", active_branch_id="", assigned_branch_ids=("b1",),
                tiene_permiso=lambda codigo: True)
    base.update(extra)
    return SimpleNamespace(**base)


def test_logistics_requires_explicit_destination_within_scope():
    politica = LogisticsAuthorizationPolicy(SessionLogisticsPermissionChecker(_sesion()))
    assert politica.require_branch("u1", "b1") == "b1"
    with pytest.raises(BranchRequiredError):
        politica.require_branch("u1", "")                 # se pide, no se toma por defecto
    with pytest.raises(LogisticsPermissionDeniedError):
        politica.require_branch("u1", "b2")               # fuera de su alcance


def test_logistics_checker_without_scope_fails_closed():
    class _SoloPermiso:
        def has_permission(self, user_id, permission):
            return True

    with pytest.raises(LogisticsPermissionDeniedError):
        LogisticsAuthorizationPolicy(_SoloPermiso()).require_branch("u1", "b1")


# ── Fase C (2026-12-01): selector «Sucursal» del inicio de sesión ───────────────

def _auditoria_de_sesion(conn) -> list[dict]:
    import json
    filas = conn.execute("SELECT accion, entidad_id, sucursal_id, valor_despues"
                         " FROM audit_logs WHERE accion='USER_SESSION_BRANCH_SELECTED'"
                         " ORDER BY rowid").fetchall()
    return [dict(accion=f[0], entidad_id=f[1], sucursal_id=f[2],
                 despues=json.loads(f[3] or "{}")) for f in filas]


def test_choice_rule_is_pure_and_matches_the_decision():
    from backend.domain.organization.branchless_session import (
        ALL_BRANCHES_LABEL, is_transversal, session_branch_choice,
    )
    assert is_transversal(company_wide=True, site_ids=())
    assert is_transversal(company_wide=False, site_ids=("a", "b"))
    assert not is_transversal(company_wide=False, site_ids=("a", "a"))
    sucursales = [("b2", "Norte"), ("b1", "Centro")]
    eleccion = session_branch_choice(workstation_type="DELIVERY_COORDINATION",
                                     transversal=True, branches=sucursales,
                                     anchor_branch_id="b2")
    assert eleccion.visible
    assert [(o.branch_id, o.label) for o in eleccion.options] == [
        ("b1", "Centro"), ("b2", "Norte"), ("", ALL_BRANCHES_LABEL)]
    assert eleccion.initial_branch_id == "b2"           # la sucursal anclada
    sin_ancla = session_branch_choice(workstation_type="ADMIN", transversal=True,
                                      branches=sucursales, anchor_branch_id=None)
    assert sin_ancla.initial_branch_id is None          # se elige, no se preselecciona
    ajena = session_branch_choice(workstation_type="ADMIN", transversal=True,
                                  branches=sucursales, anchor_branch_id="otra")
    assert ajena.initial_branch_id is None              # nunca «Todas» por omisión
    for tipo, transversal in (("POS", True), ("WAREHOUSE", True), ("LOGISTICS", False)):
        assert not session_branch_choice(workstation_type=tipo, transversal=transversal,
                                         branches=sucursales, anchor_branch_id="b1").visible


def test_selector_appears_for_transversal_user_on_logistics_station(conn):
    sitio = _estacion(conn, "DELIVERY_COORDINATION")
    otra = s.sucursal(conn, "Norte")
    usuario = _transversal(conn, sitio, otra)
    eleccion = ApplicationContextBuilder(conn).session_branch_choice(
        s.login(usuario, "logistica", sitio))
    assert eleccion.visible
    ids = [o.branch_id for o in eleccion.options]
    assert set(ids) == {sitio, otra, ""} and ids[-1] == ""
    assert eleccion.initial_branch_id == sitio


def test_selector_hidden_on_pos_or_for_single_branch_user(conn):
    sitio = _estacion(conn, "POS")
    otra = s.sucursal(conn, "Norte")
    usuario = _transversal(conn, sitio, otra)
    builder = ApplicationContextBuilder(conn)
    assert not builder.session_branch_choice(s.login(usuario, "logistica", sitio)).visible


def test_selector_hidden_for_single_branch_user_on_logistics_station(conn):
    sitio = _estacion(conn, "DELIVERY_COORDINATION")
    local = s.usuario(conn, "logistica", sitio)
    builder = ApplicationContextBuilder(conn)
    assert not builder.session_branch_choice(s.login(local, "logistica", sitio)).visible


def test_choosing_another_branch_opens_it_and_is_audited(conn):
    sitio = _estacion(conn, "DELIVERY_COORDINATION")
    otra = s.sucursal(conn, "Norte")
    ajena = s.sucursal(conn, "Sur")
    usuario = _transversal(conn, sitio, otra)
    login = s.login(usuario, "logistica", sitio)
    ctx = ApplicationContextBuilder(conn).build(login, session_branch_id=otra)
    assert ctx.branch_id == otra and ctx.branch_name == "Norte" and not ctx.branchless
    assert s.ancla(conn) == sitio                       # el anclaje no cambia
    (registro,) = _auditoria_de_sesion(conn)
    assert registro["entidad_id"] == login.session.session_id
    assert registro["despues"]["selected_branch_id"] == otra
    assert registro["despues"]["anchor_branch_id"] == sitio
    assert registro["despues"]["branchless"] is False
    with pytest.raises(SiteAccessDeniedError):          # fuera de su alcance
        ApplicationContextBuilder(conn).build(s.login(usuario, "logistica", sitio),
                                              session_branch_id=ajena)


def test_branchless_choice_is_audited_and_plain_login_is_not(conn):
    sitio = _estacion(conn, "DELIVERY_COORDINATION")
    otra = s.sucursal(conn, "Norte")
    usuario = _transversal(conn, sitio, otra)
    normal = ApplicationContextBuilder(conn).build(s.login(usuario, "logistica", sitio))
    assert normal.branch_id == sitio and not normal.branchless
    assert _auditoria_de_sesion(conn) == []
    ApplicationContextBuilder(conn).build(s.login(usuario, "logistica", sitio),
                                          branchless=True)
    (registro,) = _auditoria_de_sesion(conn)
    assert registro["despues"]["branchless"] is True
    assert registro["despues"]["selected_branch_id"] is None


def test_pos_station_cannot_pick_another_branch(conn):
    sitio = _estacion(conn, "POS")
    otra = s.sucursal(conn, "Norte")
    usuario = _transversal(conn, sitio, otra)
    with pytest.raises(SiteAccessDeniedError):
        ApplicationContextBuilder(conn).build(s.login(usuario, "logistica", sitio),
                                              session_branch_id=otra)
