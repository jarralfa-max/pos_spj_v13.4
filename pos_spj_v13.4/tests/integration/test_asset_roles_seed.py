"""SDLC-ASSET-006 · migración 416 — los 11 roles de §82 existen como roles de
datos y llevan en ``rol_permisos`` exactamente sus ``ACTIVOS.*``.

Decisión del responsable (2026-11-21): «Sigue el estándar de permisos, misma
lógica que Finanzas». El nombre indica la función; cada rol lleva UN permiso de
alcance (§72/§83) y las acciones de control van separadas de las de operación
(§84, como las de Finanzas), salvo el administrador, que lo lleva todo igual que
``admin`` en la 333/415.
"""

from __future__ import annotations

import importlib

import pytest

from backend.application.assets.permissions import ALL_ASSET_PERMISSIONS
from backend.application.assets.permissions import AssetPermissions as P
from backend.infrastructure.db.repositories.security.permission_repository import (
    SqlitePermissionRepository,
)

_M416 = "migrations.standalone.416_seed_asset_roles"
_SCOPE_CODES = {P.VIEW_OWN, P.VIEW_BRANCH, P.VIEW_COMPANY}

EXPECTED_SCOPE = {
    "asset_viewer": P.VIEW_BRANCH,
    "asset_operator": P.VIEW_BRANCH,
    "asset_custodian": P.VIEW_OWN,
    "asset_technician": P.VIEW_BRANCH,
    "asset_maintenance_supervisor": P.VIEW_BRANCH,
    "asset_manager": P.VIEW_BRANCH,
    "asset_physical_auditor": P.VIEW_BRANCH,
    "asset_disposal_approver": P.VIEW_COMPANY,
    "asset_data_steward": P.VIEW_COMPANY,
    "asset_auditor": P.VIEW_COMPANY,
}

# §84: quien hace lo primero no hace lo segundo (salvo el administrador).
SEGREGATED_PAIRS = (
    (P.DISPOSAL_REQUEST, P.DISPOSAL_APPROVE),
    (P.DISPOSAL_APPROVE, P.DISPOSAL_EXECUTE),
    (P.PHYSICAL_INVENTORY_COUNT, P.DISCREPANCY_RESOLVE),
    (P.TRANSFER_REQUEST, P.TRANSFER_RECEIVE),
    (P.TRANSFER_REQUEST, P.TRANSFER_APPROVE),
    (P.WORK_ORDER_COMPLETE, P.CAPITALIZATION_PROPOSAL_SUBMIT),
    (P.WORK_ORDER_CREATE, P.WORK_ORDER_APPROVE),
    (P.INSPECTION_EXECUTE, P.INSPECTION_APPROVE),
)


@pytest.fixture(scope="module")
def conn():
    from tests.integration._born_clean_db import make_db

    db = make_db()
    importlib.import_module("migrations.standalone.415_seed_asset_granular_permissions").run(db)
    importlib.import_module(_M416).run(db)
    yield db
    db.close()


@pytest.fixture(scope="module")
def matrix():
    return importlib.import_module(_M416).ASSET_ROLE_MATRIX


def _codes(conn, role):
    row = conn.execute("SELECT id FROM roles WHERE lower(trim(nombre))=?", (role,)).fetchone()
    assert row is not None, f"rol {role} no existe"
    return SqlitePermissionRepository(conn).role_permission_codes(str(row[0]))


def test_the_eleven_roles_of_section_82_exist(conn, matrix):
    expected = set(EXPECTED_SCOPE) | {"asset_administrator"}
    assert set(matrix) == expected
    for role in expected:
        _codes(conn, role)


def test_each_role_has_exactly_its_codes_in_rol_permisos(conn, matrix):
    for role, codes in matrix.items():
        assert _codes(conn, role) == frozenset(codes), role


def test_every_code_is_a_real_asset_permission(matrix):
    for role, codes in matrix.items():
        assert set(codes) <= ALL_ASSET_PERMISSIONS, (role, set(codes) - ALL_ASSET_PERMISSIONS)


def test_each_role_carries_exactly_one_scope(matrix):
    for role, scope in EXPECTED_SCOPE.items():
        assert set(matrix[role]) & _SCOPE_CODES == {scope}, role


def test_administrator_has_everything(matrix):
    assert set(matrix["asset_administrator"]) == ALL_ASSET_PERMISSIONS


def test_viewer_and_auditor_are_read_only(matrix):
    for role in ("asset_viewer", "asset_auditor"):
        writes = {c for c in matrix[role]
                  if not any(part in ("ver", "historial") for part in c.split(".")[1:])}
        assert not writes, (role, writes)
    assert P.AUDIT_VIEW in matrix["asset_auditor"]


def test_segregation_of_duties(matrix):
    for role, codes in matrix.items():
        if role == "asset_administrator":
            continue
        for first, second in SEGREGATED_PAIRS:
            assert not (first in codes and second in codes), (role, first, second)


def test_every_role_can_enter_the_module(matrix):
    for role, codes in matrix.items():
        assert P.VIEW in codes, role


def test_running_it_again_adds_nothing(conn):
    before = conn.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0]
    roles = conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0]
    importlib.import_module(_M416).run(conn)
    assert conn.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0] == before
    assert conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == roles


def test_it_is_registered_in_the_engine():
    from migrations.engine import MIGRATIONS

    assert any(m.version == "416" and m.module == _M416 for m in MIGRATIONS)
