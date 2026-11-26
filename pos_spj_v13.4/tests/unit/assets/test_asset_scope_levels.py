"""SDLC-ASSET-007 (decisión del responsable 2026-11-20, «Aplica todo») — los
niveles OWN y REGION de §83.

El nivel lo deciden los permisos de alcance de §72, sobre el permiso pedido:

* ``ACTIVOS.ver.empresa`` o un rol de toda la empresa → COMPANY;
* ``ACTIVOS.ver.sucursal`` → las sucursales alcanzadas; REGION si alguna le
  llega por una unidad de tipo región (estructura de organización, ORG-AUD);
* ``ACTIVOS.ver.propios`` → OWN: sólo los activos de los que es custodio;
* ninguno de los tres → nada.
"""

from __future__ import annotations

import pytest

from backend.application.assets.permissions import AssetPermissions as P
from backend.application.assets.queries.asset_read_services import (
    AssetDashboardQueryService,
    AssetDetailQueryService,
    AssetDirectoryQueryService,
    MaintenanceWorkOrderQueryService,
)
from backend.application.assets.scope_resolver import AssetScopeResolver
from backend.application.assets.scopes import NO_ASSET_SCOPE, AssetDataScope, AssetScopeLevel
from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import MaintenanceType


class _BranchScope:
    def __init__(self, allowed):
        self._allowed = allowed

    def allowed_branch_ids(self, _user_id):
        return self._allowed


def _resolver(codes, allowed, *, regional=False):
    return AssetScopeResolver(branch_scope=_BranchScope(allowed),
                              permission_codes=lambda _uid: frozenset(codes),
                              is_regional=lambda _uid: regional)


def test_view_without_any_scope_permission_resolves_to_nothing():
    assert _resolver({P.VIEW}, ("b1",)).resolve("u1", P.VIEW) == NO_ASSET_SCOPE


def test_branch_permission_resolves_to_branch():
    scope = _resolver({P.VIEW, P.VIEW_BRANCH}, ("b1",)).resolve("u1", P.VIEW)
    assert scope == AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=("b1",))


def test_branch_permission_through_a_region_resolves_to_region():
    scope = _resolver({P.VIEW, P.VIEW_BRANCH}, ("b2", "b1"), regional=True).resolve("u1", P.VIEW)
    assert scope == AssetDataScope(level=AssetScopeLevel.REGION, branch_ids=("b1", "b2"))


def test_own_permission_resolves_to_own_custody():
    scope = _resolver({P.VIEW, P.VIEW_OWN}, ("b1",)).resolve("u1", P.VIEW)
    assert scope == AssetDataScope(level=AssetScopeLevel.OWN, custodian_user_id="u1")


def test_branch_wins_over_own():
    scope = _resolver({P.VIEW, P.VIEW_OWN, P.VIEW_BRANCH}, ("b1",)).resolve("u1", P.VIEW)
    assert scope.level is AssetScopeLevel.BRANCH


def test_company_permission_resolves_to_company():
    scope = _resolver({P.VIEW, P.VIEW_COMPANY}, None).resolve("u1", P.VIEW)
    assert scope.level is AssetScopeLevel.COMPANY


def test_full_access_resolves_to_company():
    assert _resolver({"*"}, None).resolve("u1", P.VIEW).level is AssetScopeLevel.COMPANY


def test_branch_permission_without_branches_resolves_to_nothing():
    assert _resolver({P.VIEW, P.VIEW_BRANCH}, ()).resolve("u1", P.VIEW) == NO_ASSET_SCOPE


# ── aplicación de OWN y REGION en las consultas ─────────────────────────────

class _Assets:
    def __init__(self, assets):
        self._assets = {a.id: a for a in assets}

    def get(self, asset_id):
        return self._assets.get(asset_id)

    def list_by_branch(self, branch_id):
        return [a for a in self._assets.values() if a.current_branch_id == branch_id]

    def list_all(self):
        return list(self._assets.values())


class _Empty:
    def get(self, _id):
        return None

    def get_active_for_asset(self, _id):
        return None


class _WorkOrders:
    def __init__(self, items):
        self._items = items

    def list_all_open(self, *, branch_id=None):
        return list(self._items)


_MINE = Asset.create("ACT-1", "Laptop", "cat", "op-1", current_branch_id="b1")
_MINE.custodian_user_id = "u1"
_OTHER = Asset.create("ACT-2", "Báscula", "cat", "op-2", current_branch_id="b1")
_FAR = Asset.create("ACT-3", "Horno", "cat", "op-3", current_branch_id="b3")
_ASSETS = _Assets([_MINE, _OTHER, _FAR])
_OWN = AssetDataScope(level=AssetScopeLevel.OWN, custodian_user_id="u1")
_REGION = AssetDataScope(level=AssetScopeLevel.REGION, branch_ids=("b1", "b2"))


def test_own_scope_sees_only_assets_in_its_custody():
    directory = AssetDirectoryQueryService(_ASSETS, _Empty(), _Empty())
    assert [a.id for a in directory.list_all(scope=_OWN)] == [_MINE.id]
    assert [a.id for a in directory.list_by_branch("b1", scope=_OWN)] == [_MINE.id]
    detail = AssetDetailQueryService(_ASSETS, _Empty(), _Empty(), _Empty())
    assert detail.get(_OTHER.id, scope=_OWN) is None
    assert detail.get(_MINE.id, scope=_OWN) is not None
    assert AssetDashboardQueryService(_ASSETS).kpis(scope=_OWN).total_assets == 1


def test_own_scope_without_custodian_sees_nothing():
    empty_own = AssetDataScope(level=AssetScopeLevel.OWN)
    assert AssetDashboardQueryService(_ASSETS).kpis(scope=empty_own).total_assets == 0


def test_region_scope_sees_its_branches():
    directory = AssetDirectoryQueryService(_ASSETS, _Empty(), _Empty())
    assert {a.id for a in directory.list_all(scope=_REGION)} == {_MINE.id, _OTHER.id}
    assert directory.list_by_branch("b3", scope=_REGION) == []


def test_own_scope_filters_work_orders_by_asset_custody():
    wo1 = MaintenanceWorkOrder.create("WO-1", _MINE.id, MaintenanceType.CORRECTIVE, "op-4")
    wo2 = MaintenanceWorkOrder.create("WO-2", _OTHER.id, MaintenanceType.CORRECTIVE, "op-5")
    svc = MaintenanceWorkOrderQueryService(_WorkOrders([wo1, wo2]), assets=_ASSETS)
    assert [w.work_order_number for w in svc.list_all_open(scope=_OWN)] == ["WO-1"]


@pytest.mark.parametrize("level", [AssetScopeLevel.ASSIGNED])
def test_assigned_is_not_applied_yet_and_fails_closed(level):
    # ASSIGNED (técnico sobre OT) llega con SDLC-ASSET-016: hoy no ve nada.
    scope = AssetDataScope(level=level, custodian_user_id="u1")
    assert AssetDashboardQueryService(_ASSETS).kpis(scope=scope).total_assets == 0
