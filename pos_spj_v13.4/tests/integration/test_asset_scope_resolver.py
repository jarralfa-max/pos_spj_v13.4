"""SDLC-ASSET-007 — el resolvedor de alcance de Activos sobre el esquema real
(born-clean + siembra 415): administrador → empresa; gerente con el permiso →
su sucursal; gerente sin el permiso → nada."""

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
    importlib.import_module("migrations.standalone.415_seed_asset_granular_permissions").run(db)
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
    branch = _branch(conn, "Sur")
    uid = _user(conn, "gerente", branch)
    scope = AssetScopeResolver.from_connection(conn).resolve(uid, AssetPermissions.VIEW)
    assert scope.level is AssetScopeLevel.BRANCH
    assert branch in scope.branch_ids
