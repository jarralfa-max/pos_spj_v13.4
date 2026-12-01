"""SDLC-SEC-002: la autorización de dos personas en Caja exige prueba verificada en
backend, de un usuario activo y con alcance en la sucursal.

Antes `authorized_by` era una cadena que mandaba la pantalla: bastaba teclear el
id de un gerente (activo o dado de baja) para que el retiro pasara; el verificador
resolvía cualquier id contra `rol_permisos` y el alcance de sucursal del
autorizador siempre era verdadero.
"""
from __future__ import annotations

import importlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from backend.application.security.authorizer_permission_checker import (
    AuthorizerPermissionChecker,
)
from backend.application.security.permission_query_service import PermissionQueryService
from backend.bootstrap.application_context import ApplicationContext, FeatureContext
from backend.bootstrap.legacy_session_adapter import LegacySessionAdapter
from backend.domain.cash_register.exceptions import (
    CashAuthorizationRequiredError,
    CashPermissionDeniedError,
)
from backend.infrastructure.db.repositories.security.permission_repository import (
    SqlitePermissionRepository,
)
from backend.infrastructure.desktop.cash_register_factory import build_cash_register_presenter
from backend.security.credentials.password_hasher import BcryptPasswordHasher
from backend.security.credentials.password_policy import PasswordPolicy
from backend.security.provisioning.installation_repository import SqliteInstallationRepository
from backend.security.provisioning.provision_installation_use_case import (
    ProvisionInstallationUseCase,
)
from backend.security.provisioning.recovery_code_repository import SqliteRecoveryCodeRepository
from backend.shared.ids import new_uuid
from tests.integration._born_clean_db import make_db

OWNER_PASSWORD = "Correct-Horse-9!"
GERENTE_PASSWORD = "Gerente-Seguro-26!"
T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


class _Root:
    def __init__(self, conn, session):
        self.db, self.session = conn, session


def _session(conn, user_id, branch_id, role):
    perms = PermissionQueryService(SqlitePermissionRepository(conn)).permission_codes_for_user(
        user_id, branch_id)
    ctx = ApplicationContext(
        installation_id="", company_id="", branch_id=branch_id, branch_name="Centro",
        assigned_branch_ids=frozenset({branch_id}), workstation_id="ws", workstation_type="",
        user_id=user_id, user_name=role, roles=(role,), permissions=frozenset(perms),
        feature_context=FeatureContext.from_flags_dict({}), session_id=new_uuid())
    return LegacySessionAdapter(ctx)


@pytest.fixture
def caja():
    c = make_db()
    ProvisionInstallationUseCase(
        c, installation_repository=SqliteInstallationRepository(c),
        recovery_code_repository=SqliteRecoveryCodeRepository(c),
        password_hasher=BcryptPasswordHasher(), password_policy=PasswordPolicy(),
    ).execute(company_name="SPJ", branch_name="Centro", owner_username="duena",
              workstation_name="Caja 1", owner_password=OWNER_PASSWORD,
              owner_full_name="Duena", now=T0)
    for name in ("175_cash_register_bounded_context_schema",
                 "176_cash_register_configuration_schema",
                 "306_seed_cash_register_role_permissions",
                 "307_seed_cash_register_catalogs",
                 "308_cash_difference_two_person_rule"):
        importlib.import_module(f"migrations.standalone.{name}").run(c)
    branch_id = c.execute("SELECT sucursal_id FROM usuarios WHERE usuario='duena'").fetchone()[0]
    otra = new_uuid()
    c.execute("INSERT INTO sucursales (id, nombre, activa) VALUES (?, 'Norte', 1)", (otra,))
    cashier_id, gerente_id, ajeno_id = new_uuid(), new_uuid(), new_uuid()
    hasher = BcryptPasswordHasher()
    for uid, usuario, rol, sucursal in (
            (cashier_id, "ana", "cajero", branch_id),
            (gerente_id, "gerente", "gerente", branch_id),
            (ajeno_id, "ajeno", "gerente", otra)):
        c.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                  " activo) VALUES (?,?,?,?,?,?,1)",
                  (uid, usuario, usuario, hasher.hash(GERENTE_PASSWORD), rol, sucursal))
    now = "2026-08-03T00:00:00+00:00"
    register, drawer, terminal = new_uuid(), new_uuid(), new_uuid()
    c.execute("INSERT INTO cash_registers VALUES(?,?,?,?,?,?,?)",
              (register, branch_id, "CAJA-01", "ACTIVE", None, now, now))
    c.execute("INSERT INTO cash_drawers VALUES(?,?,?,?,?,?,?)",
              (drawer, branch_id, register, "CAJON-01", "ACTIVE", now, now))
    c.execute("INSERT INTO pos_terminals VALUES(?,?,?,?,?,?,?)",
              (terminal, branch_id, register, "TER-01", "ACTIVE", now, now))
    c.commit()
    presenter = build_cash_register_presenter(_Root(c, _session(c, cashier_id, branch_id,
                                                                "cajero")))
    presenter.open_cash_shift(opening_amount=Decimal("2000.00"))
    presenter.register_cash_movement(movement_type="MANUAL_INCOME", amount=Decimal("500.00"),
                                     concept="Cambio", reason_code="CHANGE_ADDITION")
    yield type("Caja", (), dict(conn=c, presenter=presenter, gerente=gerente_id, ajeno=ajeno_id,
                                cashier=cashier_id, branch=branch_id))
    c.close()


def _retiro(caja, authorized_by):
    return caja.presenter.register_cash_movement(
        movement_type="MANUAL_WITHDRAWAL", amount=Decimal("1200.00"), concept="Operacion",
        reason_code="AUTHORIZED_OPERATION", authorized_by=authorized_by)


def test_a_typed_authorizer_id_without_the_password_does_not_authorize(caja):
    with pytest.raises(CashAuthorizationRequiredError):
        _retiro(caja, caja.gerente)


def test_the_verified_authorizer_authorizes_once(caja):
    autoriza = caja.presenter.resolve_authorizer(username="gerente", password=GERENTE_PASSWORD)
    assert autoriza == caja.gerente
    _retiro(caja, autoriza)
    with pytest.raises(CashAuthorizationRequiredError):
        _retiro(caja, autoriza)          # la prueba no se reutiliza


def test_an_authorizer_deactivated_after_verifying_does_not_authorize(caja):
    autoriza = caja.presenter.resolve_authorizer(username="gerente", password=GERENTE_PASSWORD)
    caja.conn.execute("UPDATE usuarios SET activo=0 WHERE id=?", (caja.gerente,))
    caja.conn.commit()
    with pytest.raises(Exception):
        _retiro(caja, autoriza)
    assert caja.conn.execute(
        "SELECT COUNT(*) FROM cash_ledger_entries WHERE movement_type='MANUAL_WITHDRAWAL'"
    ).fetchone()[0] == 0


def test_an_inactive_user_never_has_authorizer_permissions(caja):
    checker = AuthorizerPermissionChecker(caja.conn, branch_id=caja.branch)
    assert checker.has_permission(caja.gerente, "CAJA.ver")
    caja.conn.execute("UPDATE usuarios SET activo=0 WHERE id=?", (caja.gerente,))
    caja.conn.commit()
    assert not checker.has_permission(caja.gerente, "CAJA.ver")


def test_an_authorizer_without_scope_in_the_branch_does_not_authorize(caja):
    autoriza = caja.presenter.resolve_authorizer(username="ajeno", password=GERENTE_PASSWORD)
    # Caracterización: el rol del autorizador sólo vale en su sucursal
    # (PermissionQueryService por sucursal), así que fuera de ella no tiene el permiso.
    with pytest.raises(CashPermissionDeniedError):
        _retiro(caja, autoriza)
    assert caja.conn.execute(
        "SELECT COUNT(*) FROM cash_ledger_entries WHERE movement_type='MANUAL_WITHDRAWAL'"
    ).fetchone()[0] == 0


def test_an_authorizer_of_another_branch_is_rejected_even_with_a_user_grant(caja):
    """Decisión del responsable 2026-11-20 (6): el alcance de sucursal del
    autorizador es una regla EXPLÍCITA del verificador. Antes bastaba con tener el
    permiso por una excepción de usuario (que vale en cualquier sucursal)."""
    caja.conn.execute(
        "INSERT INTO usuario_permisos (id, usuario_id, modulo, accion, permitido)"
        " VALUES (?,?,?,?,1)",
        (new_uuid(), caja.ajeno, "CAJA", "movimiento.autorizar_exceso"))
    caja.conn.commit()
    autoriza = caja.presenter.resolve_authorizer(username="ajeno", password=GERENTE_PASSWORD)
    with pytest.raises(CashPermissionDeniedError, match="alcance"):
        _retiro(caja, autoriza)
    assert caja.conn.execute(
        "SELECT COUNT(*) FROM cash_ledger_entries WHERE movement_type='MANUAL_WITHDRAWAL'"
    ).fetchone()[0] == 0


def test_an_authorizer_assigned_to_the_branch_is_accepted(caja):
    """El mismo autorizador, asignado a la sucursal de la operación, sí autoriza."""
    caja.conn.execute(
        "INSERT INTO usuario_permisos (id, usuario_id, modulo, accion, permitido)"
        " VALUES (?,?,?,?,1)",
        (new_uuid(), caja.ajeno, "CAJA", "movimiento.autorizar_exceso"))
    # Misma tabla que crea la migración 047 (no corre en `make_db()`).
    caja.conn.execute("CREATE TABLE IF NOT EXISTS usuarios_sucursales (usuario_id TEXT NOT NULL,"
                      " sucursal_id TEXT NOT NULL, es_principal INTEGER DEFAULT 0,"
                      " PRIMARY KEY(usuario_id, sucursal_id))")
    caja.conn.execute("INSERT INTO usuarios_sucursales (usuario_id, sucursal_id) VALUES (?,?)",
                      (caja.ajeno, caja.branch))
    caja.conn.commit()
    autoriza = caja.presenter.resolve_authorizer(username="ajeno", password=GERENTE_PASSWORD)
    _retiro(caja, autoriza)
