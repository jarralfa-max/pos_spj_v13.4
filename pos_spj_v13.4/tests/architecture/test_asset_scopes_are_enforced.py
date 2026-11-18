"""ASSET-2 (§83, §110) — Activos defines data scopes (OWN/ASSIGNED/BRANCH/
REGION/COMPANY/ALL) rather than trusting caller-supplied filters.

SDLC-ASSET-002: además del vocabulario, se exige que cada método público de
los servicios de consulta de Activos reciba el alcance (``scope``). Mientras
SDLC-ASSET-007 no lo construya, queda como ``xfail`` estricto: en cuanto se
cumpla, la marca se vuelve error y hay que quitarla.
"""

from __future__ import annotations

import inspect

import pytest

from backend.application.assets.queries import asset_read_services
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel


def test_asset_scope_levels_cover_master_prompt_vocabulary():
    expected = {"OWN", "ASSIGNED", "BRANCH", "REGION", "COMPANY", "ALL"}
    actual = {level.value for level in AssetScopeLevel}
    assert actual == expected


def test_asset_data_scope_is_immutable_value_object():
    scope = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=("b1",))
    assert scope.level is AssetScopeLevel.BRANCH
    assert scope.branch_ids == ("b1",)
    try:
        scope.level = AssetScopeLevel.ALL  # type: ignore[misc]
    except Exception:
        pass
    else:
        raise AssertionError("AssetDataScope debe ser inmutable (frozen dataclass)")


def _query_service_methods():
    for name, cls in inspect.getmembers(asset_read_services, inspect.isclass):
        if cls.__module__ != asset_read_services.__name__ or not name.endswith("QueryService"):
            continue
        for method_name, method in inspect.getmembers(cls, inspect.isfunction):
            if not method_name.startswith("_"):
                yield f"{name}.{method_name}", method


@pytest.mark.xfail(strict=True, reason="SDLC-ASSET-007: los servicios de consulta aún no reciben alcance")
def test_every_asset_query_method_receives_a_scope():
    methods = list(_query_service_methods())
    assert methods, "no se encontraron servicios de consulta de Activos"
    offenders = [qualname for qualname, method in methods
                 if "scope" not in inspect.signature(method).parameters]
    assert not offenders, f"métodos de consulta de Activos sin alcance: {offenders}"
