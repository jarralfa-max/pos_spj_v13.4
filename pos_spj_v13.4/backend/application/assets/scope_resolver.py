"""Resolvedor de alcance de Activos (SDLC-ASSET-007, §83).

No es un tercer modelo de alcance: se apoya en el común,
``BranchScopeQueryService.allowed_branch_ids`` (que a su vez usa
``AccessScopeResolver``, el mismo de la sesión, SDLC-ARQ-PERM-003), con
``ACTIVOS.ver.empresa`` como escape global del módulo, igual que Caja o
Inventario inyectan el suyo.

Regla (decisión del responsable 2026-11-20, «Aplica todo»). Con el permiso
pedido, el nivel lo deciden los permisos de alcance de §72:

    sin usuario / sin el permiso pedido / error al resolver → nada
    ``ACTIVOS.ver.empresa`` o rol de toda la empresa        → COMPANY
    ``ACTIVOS.ver.sucursal`` y sucursales alcanzadas        → BRANCH (esas), o
        REGION si alguna le llega por una unidad de tipo región (ORG-AUD)
    ``ACTIVOS.ver.propios``                                  → OWN (custodio)
    ninguno de los anteriores                                → nada

ASSIGNED (técnicos sobre OT) llega con SDLC-ASSET-016: no hay modelo de
asignación de OT que leer, así que aquí no se emite.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.scopes import NO_ASSET_SCOPE, AssetDataScope, AssetScopeLevel
from backend.security.permissions.codes import is_granted

logger = logging.getLogger(__name__)

_REGION_UNIT_TYPE = "REGION"


class AssetScopeResolver:
    def __init__(self, *, branch_scope, permission_codes: Callable[[str], frozenset[str]],
                 is_regional: Callable[[str], bool] | None = None) -> None:
        self._branch_scope = branch_scope
        self._permission_codes = permission_codes
        self._is_regional = is_regional or (lambda _user_id: False)

    @classmethod
    def from_connection(cls, connection) -> "AssetScopeResolver":
        from backend.application.security.branch_scope_query_service import BranchScopeQueryService
        from backend.application.security.permission_query_service import PermissionQueryService
        from backend.infrastructure.db.repositories.security.permission_repository import (
            SqlitePermissionRepository,
        )

        repository = SqlitePermissionRepository(connection)
        permissions = PermissionQueryService(repository)
        return cls(
            branch_scope=BranchScopeQueryService(
                connection, global_scope_permission=AssetPermissions.VIEW_COMPANY),
            permission_codes=lambda user_id: permissions.permission_codes_for_user(user_id, None),
            is_regional=lambda user_id: _has_regional_assignment(repository, user_id),
        )

    def resolve(self, user_id: str, permission_code: str) -> AssetDataScope:
        user_id = str(user_id or "").strip()
        if not user_id:
            return NO_ASSET_SCOPE
        try:
            codes = self._permission_codes(user_id)
            if not is_granted(codes, permission_code):
                return NO_ASSET_SCOPE
            allowed = self._branch_scope.allowed_branch_ids(user_id)
            if allowed is None:
                return AssetDataScope(level=AssetScopeLevel.COMPANY)
            if is_granted(codes, AssetPermissions.VIEW_BRANCH):
                if not allowed:
                    return NO_ASSET_SCOPE
                level = (AssetScopeLevel.REGION if self._is_regional(user_id)
                         else AssetScopeLevel.BRANCH)
                return AssetDataScope(level=level, branch_ids=tuple(sorted(allowed)))
            if is_granted(codes, AssetPermissions.VIEW_OWN):
                return AssetDataScope(level=AssetScopeLevel.OWN, custodian_user_id=user_id)
        except Exception:
            logger.exception("No se pudo resolver el alcance de Activos; se niega.")
        return NO_ASSET_SCOPE


def _has_regional_assignment(repository, user_id: str) -> bool:
    """¿Alguna asignación de rol vigente del usuario cae sobre una unidad REGION?"""
    from datetime import date

    from backend.domain.organization.role_assignment import effective_on

    if not hasattr(repository, "role_assignments"):
        return False
    today = date.today()
    for row in repository.role_assignments(user_id):
        if row.get("scope_type") != "ORG_UNIT":
            continue
        if not effective_on(row.get("valid_from"), row.get("valid_until"), today):
            continue
        if repository.org_unit_type(row.get("scope_id")) == _REGION_UNIT_TYPE:
            return True
    return False
