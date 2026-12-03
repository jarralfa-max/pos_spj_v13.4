"""Criterio 1 de SDLC-SYNC-006: cada orquestador de seguridad publica la foto de
su agregado en `security_outbox` EN LA MISMA transacción que el cambio.

Una fila por cambio (una foto por guardado, no una por fila tocada) y, si la
transacción se revierte, ninguna. Base temporal migrada con el motor oficial y
aprovisionada como una instalación real; cada prueba usa una copia.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone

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
from backend.infrastructure.db.repositories.settings.configuracion_security_repositories import (
    ConfiguracionAuditLogRepository,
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


class _Concede:
    def has_permission(self, user_id, code):
        return True


def _policy():
    return ConfiguracionAuthorizationPolicy(_Concede())


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    from migrations.engine import up

    path = tmp_path_factory.mktemp("sec_publish") / "plantilla.sqlite"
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
    # Lo que dejó el aprovisionamiento de la plantilla no cuenta aquí.
    c.execute("DELETE FROM security_outbox")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def ids(conn):
    fila = conn.execute("SELECT initial_branch_id, company_id FROM installation").fetchone()
    dueno = conn.execute("SELECT id FROM usuarios WHERE usuario='dueno'").fetchone()[0]
    return {"branch": fila[0], "company": fila[1], "owner": dueno}


def _outbox(conn) -> list[tuple]:
    """`(event_name, entity_id)` de cada fila, en orden de escritura."""
    return [(r["event_name"], r["entity_id"]) for r in conn.execute(
        "SELECT event_name, entity_id FROM security_outbox ORDER BY rowid")]


def _snapshot(conn, n=-1) -> dict:
    filas = conn.execute("SELECT payload_json FROM security_outbox ORDER BY rowid").fetchall()
    return json.loads(filas[n][0])["payload"]["snapshot"]


def _users(conn):
    return UserManagementService(SqliteUserDirectoryRepository(conn),
                                 SqliteAuditLogRepository(conn),
                                 grant_versions=SqliteGrantVersionRepository(conn),
                                 security_publisher=SecurityChangePublisher(conn))


def _roles(conn):
    return RoleManagementService(SqliteUserDirectoryRepository(conn),
                                 SqliteAuditLogRepository(conn),
                                 security_publisher=SecurityChangePublisher(conn))


def _save_user(conn, ids, *, user_id=None, role="cajero", username="ana"):
    return _users(conn).save_user(
        user_id=user_id, username=username, name="Ana", email="", role=role,
        branch_id=ids["branch"], active=True, employee_id=None,
        password_hash=None if user_id else "h", operation_id=new_uuid(), actor=ids["owner"])


# ── paso 5: usuarios y roles ─────────────────────────────────────────────
def test_save_user_publishes_one_user_snapshot(conn, ids):
    uid = _save_user(conn, ids)
    conn.commit()
    assert _outbox(conn) == [("SECURITY_USER_SNAPSHOT", uid)]
    _save_user(conn, ids, user_id=uid, role="gerente")
    conn.commit()
    assert _outbox(conn)[-1] == ("SECURITY_USER_SNAPSHOT", uid)
    assert len(_outbox(conn)) == 2
    assert _snapshot(conn)["role_id"] == conn.execute(
        "SELECT id FROM roles WHERE nombre='gerente'").fetchone()[0]


def test_set_user_active_publishes_the_inactive_snapshot(conn, ids):
    uid = _save_user(conn, ids)
    conn.commit()
    _users(conn).set_user_active(uid, False, operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    assert _outbox(conn)[-1] == ("SECURITY_USER_SNAPSHOT", uid)
    assert _snapshot(conn)["active"] is False


def test_save_role_publishes_on_create_and_on_rename(conn, ids):
    rid = _roles(conn).save_role(role_id=None, name="supervisor", description="",
                                 operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    _roles(conn).save_role(role_id=rid, name="jefe_turno", description="",
                           operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    assert _outbox(conn) == [("SECURITY_ROLE_SNAPSHOT", rid)] * 2
    assert _snapshot(conn)["name"] == "jefe_turno"


def test_user_and_role_snapshots_go_away_with_a_rollback(conn, ids):
    _save_user(conn, ids)
    _roles(conn).save_role(role_id=None, name="supervisor", description="",
                           operation_id=new_uuid(), actor=ids["owner"])
    assert len(_outbox(conn)) == 2
    conn.rollback()
    assert _outbox(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM usuarios WHERE usuario='ana'").fetchone()[0] == 0


# ── paso 6: permisos del rol y excepciones del usuario ──────────────────
def _role_permissions(conn, ids, rid, *cambios):
    return SaveRolePermissionsUseCase(conn, _policy()).execute(SaveRolePermissionsCommand(
        operation_id=new_uuid(), branch_id=ids["branch"], user_id=ids["owner"], role_id=rid,
        permissions=tuple({"module": m, "action": a, "allowed": p} for m, a, p in cambios)))


def _user_permissions(conn, ids, uid, scope, *cambios):
    return SaveUserPermissionsUseCase(conn, _policy()).execute(SaveUserPermissionsCommand(
        operation_id=new_uuid(), branch_id=ids["branch"], user_id=ids["owner"],
        target_user_id=uid, scope_branch_id=scope,
        permissions=tuple({"module": m, "action": a, "state": s} for m, a, s in cambios)))


def _clear_outbox(conn):
    conn.execute("DELETE FROM security_outbox")
    conn.commit()


def _new_role(conn, ids):
    rid = _roles(conn).save_role(role_id=None, name="supervisor", description="",
                                 operation_id=new_uuid(), actor=ids["owner"])
    conn.commit()
    _clear_outbox(conn)
    return rid


def _failing_audit(monkeypatch):
    def falla(*a, **k):
        raise RuntimeError("auditoría caída")

    monkeypatch.setattr(ConfiguracionAuditLogRepository, "record", falla)


def test_save_role_permissions_publishes_one_snapshot_per_save(conn, ids):
    rid = _new_role(conn, ids)
    _role_permissions(conn, ids, rid, ("CLIENTES", "buscar", True), ("CLIENTES", "activar", True))
    assert _outbox(conn) == [("SECURITY_ROLE_SNAPSHOT", rid)]
    assert _snapshot(conn)["granted_codes"] == ["CLIENTES.activar", "CLIENTES.buscar"]
    _role_permissions(conn, ids, rid, ("CLIENTES", "activar", False))
    assert len(_outbox(conn)) == 2 and _snapshot(conn)["granted_codes"] == ["CLIENTES.buscar"]
    _role_permissions(conn, ids, rid, ("CLIENTES", "activar", False))   # sin cambios
    assert len(_outbox(conn)) == 2


def test_save_role_permissions_rollback_leaves_no_snapshot(conn, ids, monkeypatch):
    rid = _new_role(conn, ids)
    _failing_audit(monkeypatch)
    with pytest.raises(RuntimeError):
        _role_permissions(conn, ids, rid, ("CLIENTES", "buscar", True))
    assert _outbox(conn) == []


def test_save_user_permissions_publishes_one_snapshot_per_save(conn, ids):
    uid = _save_user(conn, ids)
    conn.commit()
    _clear_outbox(conn)
    _user_permissions(conn, ids, uid, "", ("CLIENTES", "bloquear", "GRANT"),
                      ("CLIENTES", "buscar", "DENY"))
    assert _outbox(conn) == [("SECURITY_USER_SNAPSHOT", uid)]
    assert _snapshot(conn)["user_overrides"] == [
        {"code": "CLIENTES.bloquear", "granted": True},
        {"code": "CLIENTES.buscar", "granted": False}]
    _user_permissions(conn, ids, uid, ids["branch"], ("CLIENTES", "buscar", "GRANT"))
    assert len(_outbox(conn)) == 2
    assert _snapshot(conn)["branch_overrides"] == [
        {"branch_id": ids["branch"], "code": "CLIENTES.buscar", "granted": True}]
    _user_permissions(conn, ids, uid, ids["branch"], ("CLIENTES", "buscar", "INHERIT"))
    assert len(_outbox(conn)) == 3 and _snapshot(conn)["branch_overrides"] == []


def test_save_user_permissions_rollback_leaves_no_snapshot(conn, ids, monkeypatch):
    uid = _save_user(conn, ids)
    conn.commit()
    _clear_outbox(conn)
    _failing_audit(monkeypatch)
    with pytest.raises(RuntimeError):
        _user_permissions(conn, ids, uid, "", ("CLIENTES", "bloquear", "GRANT"))
    assert _outbox(conn) == []


# ── paso 7: asignaciones de rol con ámbito ───────────────────────────────
def _assignments(conn, ids, audit=None):
    return RoleAssignmentService(conn, authorization=_policy(), actor=lambda: ids["owner"],
                                 audit_log=audit or SqliteAuditLogRepository(conn),
                                 grant_versions=SqliteGrantVersionRepository(conn))


def test_assign_and_revoke_publish_the_assignment(conn, ids):
    uid = _save_user(conn, ids)
    conn.commit()
    _clear_outbox(conn)
    svc = _assignments(conn, ids)
    a = svc.assign(user_id=uid, role_id=SYSTEM_ROLE_UUIDS["gerente"], scope_type="COMPANY",
                   scope_id=ids["company"], reason="cubre")
    assert _outbox(conn) == [("SECURITY_ROLE_ASSIGNMENT_SNAPSHOT", a.id)]
    assert _snapshot(conn)["status"] == "ACTIVE"
    svc.revoke(a.id, reason="regresó")
    assert _outbox(conn) == [("SECURITY_ROLE_ASSIGNMENT_SNAPSHOT", a.id)] * 2
    assert _snapshot(conn)["status"] == "REVOKED"
    assert _snapshot(conn)["revoked_by"] == ids["owner"]


def test_a_failed_assignment_leaves_no_snapshot(conn, ids):
    uid = _save_user(conn, ids)
    conn.commit()
    _clear_outbox(conn)

    class _AuditoriaCaida:
        def record(self, **kwargs):
            raise RuntimeError("auditoría caída")

    with pytest.raises(RuntimeError):
        _assignments(conn, ids, audit=_AuditoriaCaida()).assign(
            user_id=uid, role_id=SYSTEM_ROLE_UUIDS["gerente"], scope_type="COMPANY",
            scope_id=ids["company"], reason="cubre")
    assert _outbox(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM user_role_assignments").fetchone()[0] == 0


# ── paso 8: dueño de la instalación ──────────────────────────────────────
def test_create_initial_owner_publishes_the_owner(conn, ids):
    uid = CreateInitialOwnerUseCase(conn, password_hasher=BcryptPasswordHasher(),
                                    password_policy=PasswordPolicy()).execute(
        username="dueno2", password="Correct-Horse-9!", full_name="Otro",
        branch_id=ids["branch"])
    assert _outbox(conn) == [("SECURITY_USER_SNAPSHOT", uid)]
    foto = _snapshot(conn)
    assert foto["role_id"] == SYSTEM_ROLE_UUIDS["system_owner"] and foto["active"] is True
    conn.rollback()
    assert _outbox(conn) == []


def test_provisioning_published_the_owner_in_its_transaction(template):
    c = sqlite3.connect(template)
    filas = c.execute("SELECT event_name, entity_id FROM security_outbox").fetchall()
    dueno = c.execute("SELECT id FROM usuarios WHERE usuario='dueno'").fetchone()[0]
    c.close()
    assert filas == [("SECURITY_USER_SNAPSHOT", dueno)]
