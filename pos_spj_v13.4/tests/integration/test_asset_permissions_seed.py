"""SDLC-ASSET-006 · migración 415 — los permisos ``ACTIVOS.*`` se otorgan
«igual que Finanzas» (decisión del responsable, 2026-11-02).

Finanzas (migración 333) siembra todos sus códigos granulares sólo en los roles
de acceso total, ``system_owner`` y ``admin``, y no crea roles nuevos. Activos
hace lo mismo: otorgable ya era, ahora también está otorgado.
"""

from __future__ import annotations

import importlib

import pytest

from backend.application.assets.permissions import ALL_ASSET_PERMISSIONS, AssetPermissions
from backend.infrastructure.db.repositories.security.permission_repository import (
    SqlitePermissionRepository,
)

_M333 = "migrations.standalone.333_seed_finance_granular_permissions"
_M415 = "migrations.standalone.415_seed_asset_granular_permissions"


@pytest.fixture(scope="module")
def conn():
    from tests.integration._born_clean_db import make_db

    db = make_db()
    importlib.import_module(_M333).run(db)
    importlib.import_module(_M415).run(db)
    yield db
    db.close()


def _roles(conn) -> dict[str, str]:
    return {str(r[1]).strip().lower(): str(r[0]) for r in conn.execute("SELECT id, nombre FROM roles")}


def _codes(conn, role_id: str) -> frozenset[str]:
    return SqlitePermissionRepository(conn).role_permission_codes(role_id)


def _holders(conn, module: str) -> set[str]:
    return {name for name, role_id in _roles(conn).items()
            if any(code.startswith(f"{module}.") for code in _codes(conn, role_id))}


def test_full_access_roles_receive_every_asset_permission(conn):
    roles = _roles(conn)
    for name in ("system_owner", "admin"):
        assert name in roles, f"rol {name} no sembrado en la base"
        missing = ALL_ASSET_PERMISSIONS - _codes(conn, roles[name])
        assert not missing, f"{name} sin {sorted(missing)}"


def test_asset_holders_match_finance_holders(conn):
    assert _holders(conn, "ACTIVOS") == _holders(conn, "FINANZAS") == {"system_owner", "admin"}


def test_admin_can_enter_and_create_assets(conn):
    codes = _codes(conn, _roles(conn)["admin"])
    assert {AssetPermissions.VIEW, AssetPermissions.CREATE, AssetPermissions.DASHBOARD_VIEW} <= codes


def test_no_new_roles_are_created(conn):
    from tests.integration._born_clean_db import make_db

    fresh = make_db()
    try:
        assert set(_roles(conn)) == set(_roles(fresh))
    finally:
        fresh.close()


def test_running_it_again_adds_nothing(conn):
    before = conn.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0]
    importlib.import_module(_M415).run(conn)
    assert conn.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0] == before


def test_it_is_registered_in_the_engine():
    from migrations.engine import MIGRATIONS

    assert any(m.version == "415" and m.module == _M415 for m in MIGRATIONS)
