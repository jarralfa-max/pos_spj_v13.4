class LogisticsPermissionDeniedError(PermissionError):
    pass


class LogisticsAuthorizationPolicy:
    def __init__(self, checker=None) -> None:
        self._checker = checker

    def allows(self, user_id: str, permission: str) -> bool:
        return bool(self._checker is not None and user_id
                    and self._checker.has_permission(user_id, permission))

    def require(self, user_id: str, permission: str) -> None:
        if self._checker is None or not user_id or not self._checker.has_permission(user_id, permission):
            raise LogisticsPermissionDeniedError(f"Permiso requerido: {permission}")

    def require_branch(self, user_id: str, branch_id: str, *, role: str = "destino") -> str:
        """SDLC-ARQ-SCOPE-001: Logística opera sin sucursal activa, pero cada
        sucursal que toca (origen/destino) se declara y debe estar en el alcance
        del usuario. Sin sucursal se pide; un verificador sin alcance niega."""
        from backend.domain.organization.branchless_session import require_explicit_branch

        sucursal = require_explicit_branch(branch_id, role=role)
        check = getattr(self._checker, "can_access_branch", None)
        if not user_id or not callable(check) or not check(user_id, sucursal):
            raise LogisticsPermissionDeniedError(
                f"La sucursal de {role} está fuera de tu alcance")
        return sucursal


class LogisticsPermissions:
    """Canonical `MODULO.accion` codes (see core/security/permission_catalog.py)."""

    SHIPMENT_VIEW = "LOGISTICA.embarque.ver"
    SHIPMENT_CREATE = "LOGISTICA.embarque.crear"
    CONTAINER_MANAGE = "LOGISTICA.contenedor.gestionar"
    CONTAINER_ATTACH = "LOGISTICA.contenedor.adjuntar"
    CONTAINER_MOVE = "LOGISTICA.contenedor.mover"
    CONTAINER_SEAL = "LOGISTICA.contenedor.sellar"
    SHIPMENT_DISPATCH = "LOGISTICA.embarque.despachar"
    SHIPMENT_OVERRIDE = "LOGISTICA.embarque.forzar"
    CONTAINER_RELEASE = "LOGISTICA.contenedor.liberar"
    LABEL_PRINT = "LOGISTICA.etiqueta.imprimir"
    CONTAINER_SCAN = "LOGISTICA.contenedor.escanear"
    # §28: llegada, conteo/pesaje y cierre del embarque.
    SHIPMENT_RECEIVE = "LOGISTICA.embarque.recibir"
