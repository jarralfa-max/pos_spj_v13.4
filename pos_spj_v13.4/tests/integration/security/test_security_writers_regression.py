"""Regresión T0 de SDLC-SYNC-006: lo que dejan HOY los escritores de seguridad.

Antes de que los orquestadores publiquen la foto de su agregado en
`security_outbox`, esta prueba fija qué filas deja cada uno en las tablas que
conceden o quitan permisos. Publicar no puede cambiar ninguna: sólo agrega una
fila en el outbox, que aquí no se mira.

Base temporal migrada con el motor oficial (`migrations.engine.up`) y
aprovisionada como una instalación real (`ProvisionInstallationUseCase`, que es
quien llama a `CreateInitialOwnerUseCase`). Cada prueba trabaja sobre una copia
del archivo, así que ninguna depende del orden de las demás.

Desde el paso 5 los servicios se arman como en producción, con el publicador:
la prueba demuestra que publicar no cambia lo que escriben.
"""

from __future__ import annotations

import shutil
import sqlite3
from datetime import date, datetime, timezone

import pytest

from backend.application.commands.settings_commands import (
    SaveRolePermissionsCommand,
    SaveUserPermissionsCommand,
)
from backend.application.configuracion.authorization import ConfiguracionAuthorizationPolicy
from backend.application.configuracion.settings_services import (
    RoleManagementService,
    UserManagementService,
)
from backend.application.security.role_assignment_service import RoleAssignmentService
from backend.application.security.security_change_publisher import SecurityChangePublisher
from backend.application.use_cases.save_role_permissions_use_case import (
    SaveRolePermissionsUseCase,
)
from backend.application.use_cases.save_user_permissions_use_case import (
    SaveUserPermissionsUseCase,
)
from backend.infrastructure.db.repositories.security.grant_version_repository import (
    SqliteGrantVersionRepository,
)
from backend.infrastructure.db.repositories.settings.audit_log_repository import (
    SqliteAuditLogRepository,
)
from backend.infrastructure.db.repositories.settings.user_directory_repository import (
    SqliteUserDirectoryRepository,
)
from backend.security.credentials.password_hasher import BcryptPasswordHasher
from backend.security.credentials.password_policy import PasswordPolicy
from backend.security.provisioning.create_initial_owner_use_case import (
    CreateInitialOwnerUseCase,
)
from backend.security.provisioning.installation_repository import SqliteInstallationRepository
from backend.security.provisioning.provision_installation_use_case import (
    ProvisionInstallationUseCase,
)
from backend.security.provisioning.recovery_code_repository import SqliteRecoveryCodeRepository
from backend.shared.ids import SYSTEM_ROLE_UUIDS, new_uuid

CAJERO_ROLE = SYSTEM_ROLE_UUIDS["cajero"]
#: Columnas estables de cada tabla de seguridad (sin ids aleatorios de fila ni
#: marcas de tiempo, que cambian en cada corrida).
_FINGERPRINT = {
    "usuarios": "SELECT id, usuario, nombre, COALESCE(email,''), COALESCE(rol,''),"
                " COALESCE(sucursal_id,''), COALESCE(activo,1), COALESCE(empleado_id,''),"
                " password_hash IS NOT NULL FROM usuarios",
    "roles": "SELECT id, nombre, COALESCE(descripcion,''), COALESCE(activo,1) FROM roles",
    "rol_permisos": "SELECT rol_id, modulo, accion, permitido FROM rol_permisos",
    "usuario_permisos": "SELECT usuario_id, modulo, accion, permitido FROM usuario_permisos",
    "usuario_sucursal_permisos": "SELECT usuario_id, sucursal_id, modulo, accion, permitido"
                                 " FROM usuario_sucursal_permisos",
    "usuarios_sucursales": "SELECT usuario_id, sucursal_id, COALESCE(es_principal,0)"
                           " FROM usuarios_sucursales",
    "user_role_assignments": "SELECT id, user_id, role_id, scope_type, scope_id,"
                             " COALESCE(valid_from,''), COALESCE(valid_until,''), status,"
                             " reason, COALESCE(granted_by,''), revoked_at IS NOT NULL,"
                             " COALESCE(revoked_by,''), COALESCE(revoke_reason,'')"
                             " FROM user_role_assignments",
}


class _Concede:
    def has_permission(self, user_id, code):
        return True


def _policy():
    return ConfiguracionAuthorizationPolicy(_Concede())


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    from migrations.engine import up

    path = tmp_path_factory.mktemp("sec_writers") / "plantilla.sqlite"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    up(conn)
    ProvisionInstallationUseCase(
        conn, installation_repository=SqliteInstallationRepository(conn),
        recovery_code_repository=SqliteRecoveryCodeRepository(conn),
        password_hasher=BcryptPasswordHasher(), password_policy=PasswordPolicy(),
    ).execute(company_name="SPJ", company_rfc="SPJ010101AAA", branch_name="Centro",
              branch_address="x", workstation_name="Caja 1", owner_username="dueno",
              owner_password="Correct-Horse-9!", owner_full_name="Dueño",
              owner_recovery_contact="d@example.com",
              now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def conn(template, tmp_path):
    copia = tmp_path / "erp.sqlite"
    shutil.copyfile(template, copia)
    c = sqlite3.connect(copia)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


@pytest.fixture
def ids(conn):
    fila = conn.execute("SELECT initial_branch_id, company_id FROM installation").fetchone()
    dueno = conn.execute("SELECT id FROM usuarios WHERE usuario='dueno'").fetchone()[0]
    return {"branch": fila[0], "company": fila[1], "owner": dueno}


def _fingerprint(conn) -> dict[str, set[tuple]]:
    return {t: {tuple(r) for r in conn.execute(sql)} for t, sql in _FINGERPRINT.items()}


def _diff(before, after) -> dict[str, tuple[set, set]]:
    """`{tabla: (agregadas, quitadas)}` sólo de las tablas que cambiaron."""
    salida = {}
    for tabla in before:
        mas, menos = after[tabla] - before[tabla], before[tabla] - after[tabla]
        if mas or menos:
            salida[tabla] = (mas, menos)
    return salida


def _users(conn):
    return UserManagementService(SqliteUserDirectoryRepository(conn),
                                 SqliteAuditLogRepository(conn),
                                 grant_versions=SqliteGrantVersionRepository(conn),
                                 security_publisher=SecurityChangePublisher(conn))


def _roles(conn):
    return RoleManagementService(SqliteUserDirectoryRepository(conn),
                                 SqliteAuditLogRepository(conn),
                                 security_publisher=SecurityChangePublisher(conn))


def _new_cashier(conn, ids, username="ana") -> str:
    uid = _users(conn).save_user(
        user_id=None, username=username, name="Ana", email="ana@example.com", role="cajero",
        branch_id=ids["branch"], active=True, employee_id=None, password_hash="hash-x",
        operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    return uid


# ── usuarios ─────────────────────────────────────────────────────────────
def test_save_user_create_leaves_one_user_row(conn, ids):
    antes = _fingerprint(conn)
    uid = _new_cashier(conn, ids)
    assert _diff(antes, _fingerprint(conn)) == {"usuarios": ({
        (uid, "ana", "Ana", "ana@example.com", "cajero", ids["branch"], 1, "", 1)}, set())}


def test_save_user_update_changes_only_that_row(conn, ids):
    uid = _new_cashier(conn, ids)
    antes = _fingerprint(conn)
    _users(conn).save_user(
        user_id=uid, username="ana", name="Ana María", email="am@example.com", role="gerente",
        branch_id=ids["branch"], active=True, employee_id=None, password_hash=None,
        operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    assert _diff(antes, _fingerprint(conn)) == {"usuarios": (
        {(uid, "ana", "Ana María", "am@example.com", "gerente", ids["branch"], 1, "", 1)},
        {(uid, "ana", "Ana", "ana@example.com", "cajero", ids["branch"], 1, "", 1)})}


def test_set_user_active_flips_only_activo(conn, ids):
    uid = _new_cashier(conn, ids)
    antes = _fingerprint(conn)
    _users(conn).set_user_active(uid, False, operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    assert _diff(antes, _fingerprint(conn)) == {"usuarios": (
        {(uid, "ana", "Ana", "ana@example.com", "cajero", ids["branch"], 0, "", 1)},
        {(uid, "ana", "Ana", "ana@example.com", "cajero", ids["branch"], 1, "", 1)})}


# ── roles ────────────────────────────────────────────────────────────────
def test_save_role_create_leaves_one_role_row(conn, ids):
    antes = _fingerprint(conn)
    rid = _roles(conn).save_role(role_id=None, name="supervisor", description="Turno",
                                 operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    assert _diff(antes, _fingerprint(conn)) == {"roles": ({(rid, "supervisor", "Turno", 1)},
                                                          set())}


def test_save_role_rename_drags_its_users(conn, ids):
    rid = _roles(conn).save_role(role_id=None, name="supervisor", description="Turno",
                                 operation_id=new_uuid(), actor=ids["owner"])
    uid = _users(conn).save_user(
        user_id=None, username="beto", name="Beto", email="", role="supervisor",
        branch_id=ids["branch"], active=True, employee_id=None, password_hash="h",
        operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    antes = _fingerprint(conn)
    _roles(conn).save_role(role_id=rid, name="jefe_turno", description="Turno",
                           operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    assert _diff(antes, _fingerprint(conn)) == {
        "roles": ({(rid, "jefe_turno", "Turno", 1)}, {(rid, "supervisor", "Turno", 1)}),
        "usuarios": ({(uid, "beto", "Beto", "", "jefe_turno", ids["branch"], 1, "", 1)},
                     {(uid, "beto", "Beto", "", "supervisor", ids["branch"], 1, "", 1)})}


# ── permisos del rol ─────────────────────────────────────────────────────
def test_save_role_permissions_grants_and_revokes_rows(conn, ids):
    rid = _roles(conn).save_role(role_id=None, name="supervisor", description="",
                                 operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    uc = SaveRolePermissionsUseCase(conn, _policy())

    def guardar(*cambios):
        uc.execute(SaveRolePermissionsCommand(
            operation_id=new_uuid(), branch_id=ids["branch"], user_id=ids["owner"],
            role_id=rid, permissions=tuple(
                {"module": m, "action": a, "allowed": p} for m, a, p in cambios)))

    antes = _fingerprint(conn)
    guardar(("CLIENTES", "buscar", True), ("CLIENTES", "activar", True))
    assert _diff(antes, _fingerprint(conn)) == {"rol_permisos": (
        {(rid, "CLIENTES", "buscar", 1), (rid, "CLIENTES", "activar", 1)}, set())}
    antes = _fingerprint(conn)
    guardar(("CLIENTES", "activar", False))
    assert _diff(antes, _fingerprint(conn)) == {"rol_permisos": (
        set(), {(rid, "CLIENTES", "activar", 1)})}


# ── excepciones del usuario ──────────────────────────────────────────────
def test_save_user_permissions_global_and_branch_rows(conn, ids):
    uid = _new_cashier(conn, ids)
    uc = SaveUserPermissionsUseCase(conn, _policy())

    def guardar(scope, *cambios):
        uc.execute(SaveUserPermissionsCommand(
            operation_id=new_uuid(), branch_id=ids["branch"], user_id=ids["owner"],
            target_user_id=uid, scope_branch_id=scope, permissions=tuple(
                {"module": m, "action": a, "state": s} for m, a, s in cambios)))

    antes = _fingerprint(conn)
    guardar("", ("CLIENTES", "bloquear", "GRANT"), ("CLIENTES", "buscar", "DENY"))
    assert _diff(antes, _fingerprint(conn)) == {"usuario_permisos": (
        {(uid, "CLIENTES", "bloquear", 1), (uid, "CLIENTES", "buscar", 0)}, set())}

    antes = _fingerprint(conn)
    guardar(ids["branch"], ("CLIENTES", "buscar", "GRANT"))
    assert _diff(antes, _fingerprint(conn)) == {"usuario_sucursal_permisos": (
        {(uid, ids["branch"], "CLIENTES", "buscar", 1)}, set())}

    antes = _fingerprint(conn)
    guardar("", ("CLIENTES", "bloquear", "INHERIT"))
    guardar(ids["branch"], ("CLIENTES", "buscar", "INHERIT"))
    assert _diff(antes, _fingerprint(conn)) == {
        "usuario_permisos": (set(), {(uid, "CLIENTES", "bloquear", 1)}),
        "usuario_sucursal_permisos": (set(), {(uid, ids["branch"], "CLIENTES", "buscar", 1)})}


# ── asignaciones de rol con ámbito ───────────────────────────────────────
def test_role_assignment_assign_and_revoke_rows(conn, ids):
    uid = _new_cashier(conn, ids)
    svc = RoleAssignmentService(conn, authorization=_policy(), actor=lambda: ids["owner"],
                                audit_log=SqliteAuditLogRepository(conn),
                                grant_versions=SqliteGrantVersionRepository(conn))
    gerente = SYSTEM_ROLE_UUIDS["gerente"]
    antes = _fingerprint(conn)
    a = svc.assign(user_id=uid, role_id=gerente, scope_type="COMPANY", scope_id=ids["company"],
                   reason="cubre vacaciones", valid_from=date(2026, 1, 1),
                   valid_until=date(2026, 12, 31))
    fila = (a.id, uid, gerente, "COMPANY", ids["company"], "2026-01-01", "2026-12-31", "ACTIVE",
            "cubre vacaciones", ids["owner"], 0, "", "")
    assert _diff(antes, _fingerprint(conn)) == {"user_role_assignments": ({fila}, set())}

    antes = _fingerprint(conn)
    svc.revoke(a.id, reason="regresó")
    revocada = fila[:7] + ("REVOKED", "cubre vacaciones", ids["owner"], 1, ids["owner"],
                           "regresó")
    assert _diff(antes, _fingerprint(conn)) == {"user_role_assignments": ({revocada}, {fila})}


# ── dueño de la instalación ──────────────────────────────────────────────
def test_create_initial_owner_leaves_one_owner_row(conn, ids):
    dueno = conn.execute("SELECT usuario, nombre, rol, sucursal_id, activo FROM usuarios"
                         " WHERE id=?", (ids["owner"],)).fetchone()
    assert tuple(dueno) == ("dueno", "Dueño", "system_owner", ids["branch"], 1)

    antes = _fingerprint(conn)
    uid = CreateInitialOwnerUseCase(conn, password_hasher=BcryptPasswordHasher(),
                                    password_policy=PasswordPolicy()).execute(
        username="dueno2", password="Correct-Horse-9!", full_name="Otro",
        branch_id=ids["branch"])
    conn.commit()
    assert _diff(antes, _fingerprint(conn)) == {"usuarios": ({
        (uid, "dueno2", "Otro", "", "system_owner", ids["branch"], 1, "", 1)}, set())}
