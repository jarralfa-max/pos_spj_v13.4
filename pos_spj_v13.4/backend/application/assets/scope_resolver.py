"""Resolvedor de alcance de Activos (SDLC-ASSET-007, §83).

No es un tercer modelo de alcance: se apoya en el común,
``BranchScopeQueryService.allowed_branch_ids`` (que a su vez usa
``AccessScopeResolver``, el mismo de la sesión, SDLC-ARQ-PERM-003), con
``ACTIVOS.ver.empresa`` como escape global del módulo, igual que Caja o
Inventario inyectan el suyo.

Regla:

    sin usuario / sin el permiso pedido / error al resolver → nada
    alcance de toda la empresa                               → COMPANY
    sucursales alcanzadas                                    → BRANCH (esas)
    ninguna sucursal                                         → nada

ASSIGNED (técnicos sobre OT) llega con SDLC-ASSET-016; OWN no se emite aquí.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.scopes import NO_ASSET_SCOPE, AssetDataScope, AssetScopeLevel
from backend.security.permissions.codes import is_granted

logger = logging.getLogger(__name__)


class AssetScopeResolver:
    def __init__(self, *, branch_scope, permission_codes: Callable[[str], frozenset[str]]) -> None:
        self._branch_scope = branch_scope
        self._permission_codes = permission_codes

    @classmethod
    def from_connection(cls, connection) -> "AssetScopeResolver":
        from backend.application.security.branch_scope_query_service import BranchScopeQueryService
        from backend.application.security.permission_query_service import PermissionQueryService
        from backend.infrastructure.db.repositories.security.permission_repository import (
            SqlitePermissionRepository,
        )

        permissions = PermissionQueryService(SqlitePermissionRepository(connection))
        return cls(
            branch_scope=BranchScopeQueryService(
                connection, global_scope_permission=AssetPermissions.VIEW_COMPANY),
            permission_codes=lambda user_id: permissions.permission_codes_for_user(user_id, None),
        )

    def resolve(self, user_id: str, permission_code: str) -> AssetDataScope:
        user_id = str(user_id or "").strip()
        if not user_id:
            return NO_ASSET_SCOPE
        try:
            if not is_granted(self._permission_codes(user_id), permission_code):
                return NO_ASSET_SCOPE
            allowed = self._branch_scope.allowed_branch_ids(user_id)
        except Exception:
            logger.exception("No se pudo resolver el alcance de Activos; se niega.")
            return NO_ASSET_SCOPE
        if allowed is None:
            return AssetDataScope(level=AssetScopeLevel.COMPANY)
        if not allowed:
            return NO_ASSET_SCOPE
        return AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=tuple(sorted(allowed)))
