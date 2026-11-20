"""SDLC-ASSET-007 — Activos resuelve el alcance con el resolvedor común y todo
servicio de consulta lo exige: sin alcance, nada (fallo cerrado).

Antes el tablero, sin sucursal en la sesión, sumaba toda la empresa
(`list_all()`), y ningún servicio recibía alcance ni permiso.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.asset_read_services import (
    AssetDashboardQueryService,
    AssetDetailQueryService,
    AssetDirectoryQueryService,
    AssetDisposalQueryService,
    AssetWarrantyQueryService,
    MaintenanceWorkOrderQueryService,
)
from backend.application.assets.scope_resolver import AssetScopeResolver
from backend.application.assets.scopes import (
    NO_ASSET_SCOPE,
    AssetDataScope,
    AssetScopeLevel,
)
from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import MaintenanceType
from frontend.desktop.modules.assets.assets_presenter import AssetsPresenter


# ── resolvedor ─────────────────────────────────────────────────────────────

class _BranchScope:
    """Doble del `BranchScopeQueryService` común: None = toda la empresa."""

    def __init__(self, allowed):
        self._allowed = allowed

    def allowed_branch_ids(self, user_id):
        return self._allowed


def _resolver(codes, allowed):
    return AssetScopeResolver(branch_scope=_BranchScope(allowed),
                              permission_codes=lambda _uid: frozenset(codes))


def test_no_user_resolves_to_nothing():
    assert _resolver({"*"}, None).resolve("", AssetPermissions.VIEW) == NO_ASSET_SCOPE


def test_without_the_permission_resolves_to_nothing():
    assert _resolver({"ACTIVOS.crear"}, ("b1",)).resolve("u1", AssetPermissions.VIEW) == NO_ASSET_SCOPE


def test_company_wide_reach_resolves_to_company():
    scope = _resolver({"*"}, None).resolve("u1", AssetPermissions.VIEW)
    assert scope == AssetDataScope(level=AssetScopeLevel.COMPANY)


def test_branch_reach_resolves_to_those_branches():
    scope = _resolver({"ACTIVOS.ver", "ACTIVOS.ver.sucursal"}, ("b2", "b1")).resolve(
        "u1", AssetPermissions.VIEW)
    assert scope == AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=("b1", "b2"))


def test_module_wildcard_counts_as_the_permission():
    scope = _resolver({"ACTIVOS.*"}, ("b1",)).resolve("u1", AssetPermissions.DASHBOARD_VIEW)
    assert scope.branch_ids == ("b1",)


def test_no_branches_resolves_to_nothing():
    assert _resolver({"ACTIVOS.ver", "ACTIVOS.ver.sucursal"}, ()).resolve(
        "u1", AssetPermissions.VIEW) == NO_ASSET_SCOPE


def test_resolver_failure_is_fail_closed():
    def boom(_uid):
        raise RuntimeError("sin esquema de seguridad")

    resolver = AssetScopeResolver(branch_scope=_BranchScope(None), permission_codes=boom)
    assert resolver.resolve("u1", AssetPermissions.VIEW) == NO_ASSET_SCOPE


# ── servicios de consulta ──────────────────────────────────────────────────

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

    def list_expiring(self, *, within_days=30):
        return [SimpleNamespace(asset_id="a-any")]

    def list_pending_review(self):
        return [SimpleNamespace(asset_id="a-any")]


class _WorkOrders:
    def __init__(self, work_orders):
        self._work_orders = work_orders

    def list_open_for_asset(self, asset_id):
        return [w for w in self._work_orders if w.asset_id == asset_id]

    def list_by_status(self, status):
        return [w for w in self._work_orders if w.status.value == status]

    def list_all_open(self, *, branch_id=None):
        return list(self._work_orders)


_A1 = Asset.create("ACT-1", "Báscula", "cat", "op-1", current_branch_id="b1")
_A2 = Asset.create("ACT-2", "Horno", "cat", "op-2", current_branch_id="b2")
_ASSETS = _Assets([_A1, _A2])
_B1 = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=("b1",))
_COMPANY = AssetDataScope(level=AssetScopeLevel.COMPANY)


def test_dashboard_without_branch_counts_only_the_scope():
    svc = AssetDashboardQueryService(_ASSETS)
    assert svc.kpis(scope=_B1).total_assets == 1
    assert svc.kpis(scope=_COMPANY).total_assets == 2
    assert svc.kpis(scope=NO_ASSET_SCOPE).total_assets == 0


def test_dashboard_with_a_branch_outside_the_scope_counts_nothing():
    assert AssetDashboardQueryService(_ASSETS).kpis(branch_id="b2", scope=_B1).total_assets == 0


def test_directory_filters_by_scope():
    svc = AssetDirectoryQueryService(_ASSETS, _Empty(), _Empty())
    assert [a.id for a in svc.list_all(scope=_B1)] == [_A1.id]
    assert svc.list_by_branch("b2", scope=_B1) == []
    assert len(svc.list_all(scope=_COMPANY)) == 2
    assert svc.list_all(scope=NO_ASSET_SCOPE) == []


def test_detail_hides_assets_outside_the_scope():
    svc = AssetDetailQueryService(_ASSETS, _Empty(), _Empty(), _Empty())
    assert svc.get(_A2.id, scope=_B1) is None
    assert svc.get(_A1.id, scope=_B1).asset.id == _A1.id


def test_work_orders_follow_the_asset_branch():
    wo1 = MaintenanceWorkOrder.create("WO-1", _A1.id, MaintenanceType.CORRECTIVE, "op-3")
    wo2 = MaintenanceWorkOrder.create("WO-2", _A2.id, MaintenanceType.CORRECTIVE, "op-4")
    svc = MaintenanceWorkOrderQueryService(_WorkOrders([wo1, wo2]), assets=_ASSETS)
    assert [w.work_order_number for w in svc.list_all_open(scope=_B1)] == ["WO-1"]
    assert svc.list_open_for_asset(_A2.id, scope=_B1) == []
    assert len(svc.list_all_open(scope=_COMPANY)) == 2


def test_branch_scope_without_asset_lookup_is_fail_closed():
    wo1 = MaintenanceWorkOrder.create("WO-1", _A1.id, MaintenanceType.CORRECTIVE, "op-5")
    svc = MaintenanceWorkOrderQueryService(_WorkOrders([wo1]))
    assert svc.list_all_open(scope=_B1) == []
    assert AssetWarrantyQueryService(_Empty()).list_expiring(scope=_B1) == []
    assert AssetDisposalQueryService(_Empty()).list_pending_review(scope=_B1) == []


@pytest.mark.parametrize("call", [
    lambda: AssetDashboardQueryService(_ASSETS).kpis(),
    lambda: AssetDirectoryQueryService(_ASSETS, _Empty(), _Empty()).list_all(),
])
def test_scope_is_mandatory(call):
    with pytest.raises(TypeError):
        call()


# ── presentador ────────────────────────────────────────────────────────────

class _Session:
    user_id = "u1"
    sucursal_id = ""

    def tiene_permiso(self, _code):
        return True


class _Dashboard:
    def __init__(self):
        self.calls = []

    def kpis(self, *, branch_id=None, scope):
        self.calls.append((branch_id, scope))
        from backend.application.assets.queries.dto import AssetDashboardKPIsDTO
        return AssetDashboardKPIsDTO(0, 0, 0, 0, 0)


def test_presenter_without_resolver_passes_no_scope():
    dashboard = _Dashboard()
    AssetsPresenter(session_context=_Session(), query_services={"dashboard": dashboard}).dashboard()
    assert dashboard.calls == [(None, NO_ASSET_SCOPE)]


def test_presenter_resolves_scope_for_the_route_permission():
    seen = []

    class _Resolver:
        def resolve(self, user_id, permission_code):
            seen.append((user_id, permission_code))
            return _B1

    dashboard = _Dashboard()
    AssetsPresenter(session_context=_Session(), query_services={"dashboard": dashboard},
                    scope_resolver=_Resolver()).dashboard()
    assert seen == [("u1", AssetPermissions.DASHBOARD_VIEW)]
    assert dashboard.calls == [(None, _B1)]
