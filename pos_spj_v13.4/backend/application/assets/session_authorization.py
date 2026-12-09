"""Verificador de permisos de Activos sobre la sesión viva (SDLC-ASSET-011).

Mismo contrato que ``CustomerSessionPermissionChecker``: concede sólo si la
sesión está activa, pertenece al usuario que pide y tiene el código canónico
``ACTIVOS.*`` (``session.tiene_permiso``). Sin sesión, usuario distinto o sin
``tiene_permiso`` → niega.
"""

from __future__ import annotations


class AssetSessionPermissionChecker:
    def __init__(self, session) -> None:
        self._session = session

    def has_permission(self, user_id: str, permission_code: str) -> bool:
        session = self._session
        if session is None or not bool(getattr(session, "is_active", True)):
            return False
        session_user_id = str(getattr(session, "user_id", "") or "").strip()
        if not session_user_id or session_user_id != str(user_id or "").strip():
            return False
        check = getattr(session, "tiene_permiso", None)
        return bool(callable(check) and check(permission_code))
