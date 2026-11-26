"""ASSET-1 (§9-10, §16) — canonical asset.* route registry.

SDLC-ASSET-002: antes sólo buscaba 3 cadenas en el texto del archivo. Ahora
importa el registro y exige las 36 rutas de §9, ids únicos, un permiso
``ACTIVOS.*`` real del catálogo de Activos por ruta y una capacidad que
exista en ``AssetsCapabilities``.
"""

from __future__ import annotations

from dataclasses import fields

from backend.application.assets.permissions import ALL_ASSET_PERMISSIONS
from frontend.desktop.modules.assets.assets_routes import ASSET_ROUTES
from frontend.desktop.modules.assets.view_models import AssetsCapabilities

CANONICAL_ASSET_ROUTE_IDS = frozenset({
    "assets.overview",
    "assets.directory", "assets.create", "assets.detail", "assets.categories",
    "assets.locations", "assets.custody", "assets.assignments", "assets.tags",
    "assets.maintenance.overview", "assets.maintenance.plan",
    "assets.maintenance.work_orders", "assets.maintenance.calendar",
    "assets.maintenance.corrective", "assets.maintenance.inspections",
    "assets.maintenance.overdue", "assets.maintenance.history",
    "assets.costs", "assets.improvements", "assets.capitalization_proposals",
    "assets.depreciation_projection",
    "assets.movements", "assets.transfers", "assets.loans",
    "assets.physical_inventory", "assets.physical_counts", "assets.missing",
    "assets.documents", "assets.warranties", "assets.insurance",
    "assets.disposals", "assets.disposal_requests", "assets.disposal_history",
    "assets.alerts", "assets.audit", "assets.settings",
})


def test_asset_routes_are_registered():
    route_ids = [route.route_id for route in ASSET_ROUTES]
    assert len(CANONICAL_ASSET_ROUTE_IDS) == 36
    assert len(route_ids) == len(set(route_ids)), "ids de ruta de Activos duplicados"
    assert set(route_ids) == CANONICAL_ASSET_ROUTE_IDS, (
        f"faltan: {sorted(CANONICAL_ASSET_ROUTE_IDS - set(route_ids))}; "
        f"sobran: {sorted(set(route_ids) - CANONICAL_ASSET_ROUTE_IDS)}")


def test_every_asset_route_requires_a_real_asset_permission():
    offenders = [f"{route.route_id}: {route.required_permission!r}" for route in ASSET_ROUTES
                 if route.required_permission not in ALL_ASSET_PERMISSIONS]
    assert not offenders, "rutas de Activos con permiso inexistente:\n" + "\n".join(offenders)


def test_every_asset_route_capability_exists():
    capability_names = {field.name for field in fields(AssetsCapabilities)}
    offenders = [f"{route.route_id}: {route.capability!r}" for route in ASSET_ROUTES
                 if route.capability not in capability_names]
    assert not offenders, "rutas de Activos con capacidad inexistente:\n" + "\n".join(offenders)
