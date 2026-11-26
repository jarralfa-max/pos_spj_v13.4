"""SDLC-ASSET-007 — el resolvedor de alcance de Activos sobre el esquema real
(born-clean + siembra 415): administrador → empresa; gerente con el permiso →
su sucursal; gerente sin el permiso → nada; asignación sobre una región →
REGION con las sucursales de la región; sólo «ver propios» → OWN."""

from __future__ import annotations

import importlib

import pytest

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.scope_resolver import AssetScopeResolver
from backend.application.assets.scopes import NO_ASSET_SCOPE, AssetScopeLevel
from backend.shared.ids import new_uuid


@pytest.fixture(scope="module")
def conn():
    from tests.integration._born_clean_db import make_db

    db = make_db()
    for name in ("351_organizational_structure", "353_user_role_assignments",
                 "415_seed_asset_granular_permissions"):
        importlib.import_module(f"migrations.standalone.{name}").run(db)
    yield db
    db.close()


def _branch(conn, name):
    bid = new_uuid()
    conn.execute("INSERT INTO sucursales (id, nombre, activa) VALUES (?,?,1)", (bid, name))
    return bid


def _user(conn, role, branch_id):
    uid = new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES (?,?,?,?,?,?,1)",
                 (uid, role, f"{role}-{uid[-6:]}", "x", role, branch_id))
    return uid


def _grant(conn, role, code):
    role_id = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?", (role,)).fetchone()[0]
    module, action = code.split(".", 1)
    conn.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido) VALUES (?,?,?,?,1)",
                 (new_uuid(), role_id, module, action))


def test_admin_resolves_to_company(conn):
    uid = _user(conn, "admin", _branch(conn, "Centro"))
    scope = AssetScopeResolver.from_connection(conn).resolve(uid, AssetPermissions.VIEW)
    assert scope.level is AssetScopeLevel.COMPANY


def test_manager_without_asset_permission_resolves_to_nothing(conn):
    uid = _user(conn, "gerente", _branch(conn, "Norte"))
    assert AssetScopeResolver.from_connection(conn).resolve(uid, AssetPermissions.VIEW) == NO_ASSET_SCOPE


def test_manager_with_permission_resolves_to_own_branch(conn):
    _grant(conn, "gerente", AssetPermissions.VIEW)
    _grant(conn, "gerente", AssetPermissions.VIEW_BRANCH)
    branch = _branch(conn, "Sur")
    uid = _user(conn, "gerente", branch)
    scope = AssetScopeResolver.from_connection(conn).resolve(uid, AssetPermissions.VIEW)
    assert scope.level is AssetScopeLevel.BRANCH
    assert branch in scope.branch_ids


def _unit(conn, unit_type, name, parent_id=None, unit_id=None):
    uid = unit_id or new_uuid()
    conn.execute(
        "INSERT INTO org_units (id, company_id, parent_id, unit_type, code, name, status,"
        " created_at, updated_at) VALUES (?,?,?,?,?,?,'ACTIVE',datetime('now'),datetime('now'))",
        (uid, "empresa-prueba", parent_id, unit_type, f"{name}-{uid[-6:]}", name))
    return uid


def _assign(conn, user_id, role, unit_id):
    role_id = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?", (role,)).fetchone()[0]
    conn.execute(
        "INSERT INTO user_role_assignments (id, user_id, role_id, scope_type, scope_id, status,"
        " reason, created_at) VALUES (?,?,?,'ORG_UNIT',?,'ACTIVE','prueba',datetime('now'))",
        (new_uuid(), user_id, role_id, unit_id))


def test_assignment_over_a_region_resolves_to_region(conn):
    _grant(conn, "almacen", AssetPermissions.VIEW)
    _grant(conn, "almacen", AssetPermissions.VIEW_BRANCH)
    region = _unit(conn, "REGION", "Bajio")
    b1, b2 = _branch(conn, "Leon"), _branch(conn, "Irapuato")
    _unit(conn, "RETAIL_BRANCH", "Leon", parent_id=region, unit_id=b1)
    _unit(conn, "RETAIL_BRANCH", "Irapuato", parent_id=region, unit_id=b2)
    uid = _user(conn, "almacen", None)
    _assign(conn, uid, "almacen", region)
    scope = AssetScopeResolver.from_connection(conn).resolve(uid, AssetPermissions.VIEW)
    assert scope.level is AssetScopeLevel.REGION
    assert set(scope.branch_ids) == {b1, b2}


def test_only_view_own_resolves_to_own_custody(conn):
    _grant(conn, "cajero", AssetPermissions.VIEW)
    _grant(conn, "cajero", AssetPermissions.VIEW_OWN)
    uid = _user(conn, "cajero", _branch(conn, "Oriente"))
    scope = AssetScopeResolver.from_connection(conn).resolve(uid, AssetPermissions.VIEW)
    assert scope.level is AssetScopeLevel.OWN
    assert scope.custodian_user_id == uid
