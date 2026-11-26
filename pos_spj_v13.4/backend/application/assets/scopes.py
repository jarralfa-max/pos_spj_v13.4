"""Data scopes for the Assets/EAM bounded context (§83).

A permission says *whether* a user may act; a scope says *which rows* they
may see/act on. A custodian sees their own assigned assets, a technician sees
work orders assigned to them, a branch manager sees their branch, an asset
manager sees the company, an auditor sees an authorized global read.

QueryServices/UseCases built in later ASSET phases take an ``AssetDataScope``
alongside the permission check rather than trusting a caller-supplied branch
filter — the resolver is the single place that turns "this user, this
permission" into "these branch_ids / this custodian_id".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class AssetScopeLevel(str, Enum):
    OWN = "OWN"
    ASSIGNED = "ASSIGNED"
    BRANCH = "BRANCH"
    REGION = "REGION"
    COMPANY = "COMPANY"
    ALL = "ALL"


@dataclass(frozen=True, slots=True)
class AssetDataScope:
    """Resolved scope for one user/permission pair.

    ``branch_ids``/``custodian_user_id`` are populated only for the scope
    levels that need them (BRANCH/REGION → branch_ids, OWN/ASSIGNED →
    custodian_user_id); COMPANY/ALL leave both unset (no filter applied).
    """

    level: AssetScopeLevel
    branch_ids: tuple[str, ...] = ()
    custodian_user_id: str | None = None


#: Alcance vacío: ninguna sucursal. Es lo que se usa cuando no se puede
#: resolver (sin usuario, sin permiso, sin resolvedor): fallar cerrado.
NO_ASSET_SCOPE = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=())

_UNRESTRICTED = frozenset({AssetScopeLevel.COMPANY, AssetScopeLevel.ALL})
_BY_BRANCH = frozenset({AssetScopeLevel.BRANCH, AssetScopeLevel.REGION})


def is_unrestricted(scope: AssetDataScope) -> bool:
    """COMPANY/ALL: sin filtro de sucursal."""
    return scope.level in _UNRESTRICTED


def scope_branch_ids(scope: AssetDataScope) -> tuple[str, ...]:
    """Sucursales que cubre un alcance por sucursal; vacío para OWN/ASSIGNED
    (aún no se aplican: ASSIGNED llega con SDLC-ASSET-016) y para el vacío."""
    return tuple(scope.branch_ids) if scope.level in _BY_BRANCH else ()


def scope_covers_branch(scope: AssetDataScope, branch_id: str | None) -> bool:
    if is_unrestricted(scope):
        return True
    return bool(branch_id) and branch_id in scope_branch_ids(scope)


def is_own(scope: AssetDataScope) -> bool:
    return scope.level is AssetScopeLevel.OWN


def scope_covers_asset(scope: AssetDataScope, asset) -> bool:
    """¿El alcance cubre este activo? OWN: sólo si el usuario es su custodio."""
    if asset is None:
        return False
    if is_own(scope):
        custodian = getattr(asset, "custodian_user_id", None)
        return bool(scope.custodian_user_id) and custodian == scope.custodian_user_id
    return scope_covers_branch(scope, getattr(asset, "current_branch_id", None))


class AssetDataScopeResolver(Protocol):
    """Resolves the data scope a user is authorized to see for a given
    permission code. Concrete implementation lands with the QueryServices
    (ASSET-14) — this is the contract other phases build against."""

    def resolve(self, user_id: str, permission_code: str) -> AssetDataScope: ...
