"""QueryServices for the Assets/EAM bounded context (ASSET-14, §63).

Depend only on the domain's Protocol repository ports (constructor
injection) — never on a concrete SQLite implementation. A future
infrastructure phase that builds real repositories automatically makes these
usable end-to-end; a real implementation of ``AssetRepositoryPort.
list_by_branch`` is also free to internally JOIN against categories/locations
for efficiency, the N+1 lookups here are an interim shape, not a contract.

SDLC-ASSET-007: every public method takes a mandatory ``scope``
(``AssetDataScope``, from ``AssetScopeResolver``) and never returns rows outside
it. An empty scope returns nothing (fail closed). Services whose rows only
carry ``asset_id`` resolve the branch through an optional ``assets`` port; a
branch scope without that port returns nothing.
"""

from __future__ import annotations

from typing import Protocol

from backend.domain.assets.enums import AssetStatus
from backend.domain.assets.repository_ports import (
    AssetAssignmentRepositoryPort,
    AssetCategoryRepositoryPort,
    AssetDisposalRequestRepositoryPort,
    AssetLocationRepositoryPort,
    AssetRepositoryPort,
    AssetTagRepositoryPort,
    AssetWarrantyRepositoryPort,
    MaintenanceWorkOrderRepositoryPort,
)
from backend.application.assets.scopes import (
    AssetDataScope,
    is_own,
    is_unrestricted,
    scope_branch_ids,
    scope_covers_asset,
    scope_covers_branch,
)
from backend.application.assets.queries.dto import (
    AssetDashboardKPIsDTO,
    AssetDetailDTO,
    AssetSummaryDTO,
    DisposalRequestSummaryDTO,
    MaintenanceWorkOrderSummaryDTO,
    WarrantyAlertDTO,
)

class AssetDisplayNamesPort(Protocol):
    """Nombres legibles de otros contextos (sucursal, usuario) para mostrar en
    el directorio — nunca un UUID en pantalla (SDLC-ASSET-012)."""

    def branch_name(self, branch_id: str) -> str | None: ...
    def user_name(self, user_id: str) -> str | None: ...


def _asset_to_summary(asset, categories: AssetCategoryRepositoryPort,
                       locations: AssetLocationRepositoryPort, *,
                       tags: AssetTagRepositoryPort | None = None,
                       names: AssetDisplayNamesPort | None = None) -> AssetSummaryDTO:
    category = categories.get(asset.asset_category_id)
    location = locations.get(asset.current_location_id) if asset.current_location_id else None
    active_tags = tags.list_active_for_asset(asset.id) if tags is not None else []
    branch_id = asset.current_branch_id
    custodian = asset.custodian_user_id
    return AssetSummaryDTO(
        id=asset.id, asset_number=asset.asset_number, name=asset.name,
        category_name=category.name if category else None,
        branch_id=branch_id,
        location_name=location.name if location else None,
        custodian_user_id=custodian, status=asset.status,
        condition=asset.condition, criticality=asset.criticality,
        serial_number=getattr(asset, "serial_number", None),
        tag_number=active_tags[0].tag_number if active_tags else None,
        category_id=asset.asset_category_id,
        location_id=asset.current_location_id,
        branch_name=names.branch_name(branch_id) if names is not None and branch_id else None,
        custodian_name=names.user_name(custodian) if names is not None and custodian else None,
        warranty_status=getattr(asset, "warranty_status", None),
    )


def _scoped_assets(assets: AssetRepositoryPort, scope: AssetDataScope) -> list:
    if is_unrestricted(scope):
        return list(assets.list_all())
    if is_own(scope):
        return [a for a in assets.list_all() if scope_covers_asset(scope, a)]
    items: list = []
    for branch_id in scope_branch_ids(scope):
        items.extend(assets.list_by_branch(branch_id))
    return items


def _asset_visible(assets: AssetRepositoryPort | None, scope: AssetDataScope,
                   asset_id: str) -> bool:
    if is_unrestricted(scope):
        return True
    if assets is None or not (is_own(scope) or scope_branch_ids(scope)):
        return False
    return scope_covers_asset(scope, assets.get(asset_id))


class AssetDirectoryQueryService:
    def __init__(self, assets: AssetRepositoryPort, categories: AssetCategoryRepositoryPort,
                 locations: AssetLocationRepositoryPort, *,
                 tags: AssetTagRepositoryPort | None = None,
                 names: AssetDisplayNamesPort | None = None) -> None:
        self._assets = assets
        self._categories = categories
        self._locations = locations
        self._tags = tags
        self._names = names

    def _summary(self, asset) -> AssetSummaryDTO:
        return _asset_to_summary(asset, self._categories, self._locations,
                                 tags=self._tags, names=self._names)

    def list_by_branch(self, branch_id: str, *, scope: AssetDataScope) -> list[AssetSummaryDTO]:
        if not (is_own(scope) or scope_covers_branch(scope, branch_id)):
            return []
        return [self._summary(a) for a in self._assets.list_by_branch(branch_id)
                if scope_covers_asset(scope, a)]

    def list_all(self, *, scope: AssetDataScope) -> list[AssetSummaryDTO]:
        return [self._summary(a) for a in _scoped_assets(self._assets, scope)]


class AssetDetailQueryService:
    """``assignments`` es opcional mientras no exista la persistencia de custodia
    (SDLC-ASSET-014): sin él, «custodio activo» sale del custodio del activo."""

    def __init__(self, assets: AssetRepositoryPort, categories: AssetCategoryRepositoryPort,
                 locations: AssetLocationRepositoryPort,
                 assignments: AssetAssignmentRepositoryPort | None, *,
                 tags: AssetTagRepositoryPort | None = None,
                 names: AssetDisplayNamesPort | None = None) -> None:
        self._assets = assets
        self._categories = categories
        self._locations = locations
        self._assignments = assignments
        self._tags = tags
        self._names = names

    def get(self, asset_id: str, *, scope: AssetDataScope) -> AssetDetailDTO | None:
        asset = self._assets.get(asset_id)
        if not scope_covers_asset(scope, asset):
            return None
        summary = _asset_to_summary(asset, self._categories, self._locations,
                                    tags=self._tags, names=self._names)
        if self._assignments is not None:
            has_custody = self._assignments.get_active_for_asset(asset_id) is not None
        else:
            has_custody = bool(asset.custodian_user_id)
        return AssetDetailDTO(
            asset=summary, description=asset.description, manufacturer=asset.manufacturer,
            model=asset.model, serial_number=asset.serial_number,
            has_active_assignment=has_custody,
        )


class AssetDashboardQueryService:
    def __init__(self, assets: AssetRepositoryPort) -> None:
        self._assets = assets

    def kpis(self, *, branch_id: str | None = None,
             scope: AssetDataScope) -> AssetDashboardKPIsDTO:
        if branch_id:
            items = [a for a in self._assets.list_by_branch(branch_id)
                     if scope_covers_asset(scope, a)]
        else:
            items = _scoped_assets(self._assets, scope)
        return AssetDashboardKPIsDTO(
            total_assets=len(items),
            available=sum(1 for a in items if a.status is AssetStatus.AVAILABLE),
            in_maintenance=sum(1 for a in items if a.status is AssetStatus.IN_MAINTENANCE),
            out_of_service=sum(1 for a in items if a.status is AssetStatus.OUT_OF_SERVICE),
            disposal_pending=sum(1 for a in items if a.status is AssetStatus.DISPOSAL_PENDING),
        )


class MaintenanceWorkOrderQueryService:
    def __init__(self, work_orders: MaintenanceWorkOrderRepositoryPort, *,
                 assets: AssetRepositoryPort | None = None) -> None:
        self._work_orders = work_orders
        self._assets = assets

    def _to_summary(self, wo) -> MaintenanceWorkOrderSummaryDTO:
        return MaintenanceWorkOrderSummaryDTO(
            id=wo.id, work_order_number=wo.work_order_number, asset_id=wo.asset_id,
            status=wo.status.value, priority=wo.priority, scheduled_at=wo.scheduled_at,
        )

    def _visible(self, items, scope: AssetDataScope) -> list[MaintenanceWorkOrderSummaryDTO]:
        return [self._to_summary(wo) for wo in items
                if _asset_visible(self._assets, scope, wo.asset_id)]

    def list_open_for_asset(self, asset_id: str, *,
                            scope: AssetDataScope) -> list[MaintenanceWorkOrderSummaryDTO]:
        return self._visible(self._work_orders.list_open_for_asset(asset_id), scope)

    def list_by_status(self, status: str, *,
                       scope: AssetDataScope) -> list[MaintenanceWorkOrderSummaryDTO]:
        return self._visible(self._work_orders.list_by_status(status), scope)

    def list_all_open(self, *, branch_id: str | None = None,
                      scope: AssetDataScope) -> list[MaintenanceWorkOrderSummaryDTO]:
        if branch_id and not (is_own(scope) or scope_covers_branch(scope, branch_id)):
            return []
        return self._visible(self._work_orders.list_all_open(branch_id=branch_id), scope)


class AssetWarrantyQueryService:
    def __init__(self, warranties: AssetWarrantyRepositoryPort, *,
                 assets: AssetRepositoryPort | None = None) -> None:
        self._warranties = warranties
        self._assets = assets

    def list_expiring(self, *, within_days: int = 30,
                      scope: AssetDataScope) -> list[WarrantyAlertDTO]:
        return [
            WarrantyAlertDTO(id=w.id, asset_id=w.asset_id, provider_id=w.provider_id,
                             expires_at=w.expires_at, status=w.status)
            for w in self._warranties.list_expiring(within_days=within_days)
            if _asset_visible(self._assets, scope, w.asset_id)
        ]


class AssetDisposalQueryService:
    def __init__(self, requests: AssetDisposalRequestRepositoryPort, *,
                 assets: AssetRepositoryPort | None = None) -> None:
        self._requests = requests
        self._assets = assets

    def list_pending_review(self, *, scope: AssetDataScope) -> list[DisposalRequestSummaryDTO]:
        return [
            DisposalRequestSummaryDTO(id=r.id, asset_id=r.asset_id, reason=r.reason,
                                      status=r.status, requested_by=r.requested_by)
            for r in self._requests.list_pending_review()
            if _asset_visible(self._assets, scope, r.asset_id)
        ]
