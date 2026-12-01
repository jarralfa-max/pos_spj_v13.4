"""Verificador para operaciones con DOS personas: quien opera (sesión) y quien
autoriza (otro usuario).

Caja exige en un reembolso que quien lo pide tenga `CAJA.reembolso.solicitar`
y que OTRA persona con `CAJA.reembolso.autorizar` lo autorice. Con sólo el
verificador de sesión, el autorizador se denegaba siempre (la sesión no es
suya); con sólo `AuthorizerPermissionChecker`, cualquiera con permisos en la
base podría operar sin sesión. Este combina ambos: el usuario de la sesión se
valida contra la sesión; cualquier otro, contra `rol_permisos`
(`AuthorizerPermissionChecker`, que ya aplica los overrides por sucursal).

El alcance por sucursal sigue la misma regla: el de la sesión con su checker de
sesión; el autorizador, con `AuthorizerBranchScopeChecker` (decisión del
responsable 2026-11-20, SDLC-SEC-002): su alcance en la sucursal de la operación
es una regla EXPLÍCITA, no sólo lo que deje pasar la resolución de permisos (una
excepción por usuario vale en cualquier sucursal).
"""

from __future__ import annotations

from backend.application.security.access_scope import AccessScopeResolver
from backend.infrastructure.db.repositories.security.permission_repository import (
    SqlitePermissionRepository,
)


class AuthorizerBranchScopeChecker:
    """¿El autorizador alcanza la sucursal de la operación?

    Sí sólo si está activo y uno de sus roles vale ahí: rol principal en su
    sucursal propia o asignada (`usuarios_sucursales`), un rol con ámbito que
    cubra la sucursal, o un rol de acceso total / de empresa.
    """

    def __init__(self, connection) -> None:
        self._conn = connection

    def can_access_branch(self, *, user_id: str, branch_id: str) -> bool:
        user_id = str(user_id or "").strip()
        branch_id = str(branch_id or "").strip()
        if not user_id or not branch_id:
            return False
        repository = SqlitePermissionRepository(self._conn)
        if not repository.user_is_active(user_id):
            return False
        return AccessScopeResolver(repository).covers(user_id, branch_id)


class SessionOrAuthorizerPermissionChecker:
    def __init__(self, *, session, session_checker, authorizer_checker) -> None:
        self._session = session
        self._session_checker = session_checker
        self._authorizer_checker = authorizer_checker

    def _is_session_user(self, user_id: str) -> bool:
        return str(user_id or "").strip() == str(getattr(self._session, "user_id", "") or "").strip()

    def has_permission(self, user_id: str, permission_code: str) -> bool:
        if self._is_session_user(user_id):
            return self._session_checker.has_permission(user_id, permission_code)
        return self._authorizer_checker.has_permission(user_id, permission_code)


class SessionOrAuthorizerBranchScopeChecker:
    def __init__(self, *, session, session_scopes, authorizer_scopes=None) -> None:
        self._session = session
        self._session_scopes = session_scopes
        self._authorizer_scopes = authorizer_scopes

    def can_access_branch(self, *, user_id: str, branch_id: str) -> bool:
        if str(user_id or "").strip() == str(getattr(self._session, "user_id", "") or "").strip():
            return self._session_scopes.can_access_branch(user_id=user_id, branch_id=branch_id)
        if self._authorizer_scopes is not None:
            return self._authorizer_scopes.can_access_branch(user_id=user_id, branch_id=branch_id)
        # Sin verificador de alcance del autorizador (módulos aún no migrados):
        # queda acotado sólo por la resolución de permisos por sucursal.
        return True
