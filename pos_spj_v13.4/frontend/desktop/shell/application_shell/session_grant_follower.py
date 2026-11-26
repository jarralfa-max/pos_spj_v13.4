"""El menú y la guarda de rutas siguen los permisos VIGENTES (SDLC-ARQ-SESS-001).

`LegacySessionAdapter` ya recargaba permisos y roles cuando cambia una concesión
(PER-08), pero el shell se quedaba con el contexto del inicio de sesión: la barra
lateral seguía mostrando la entrada revocada y la pantalla abierta seguía a la
vista. Esta pieza lleva el contexto efectivo de la sesión al router, al menú y a
la barra superior, y saca al usuario de la pantalla que ya no le corresponde.

El único que consume `SessionGrantRefresher.changed()` es el adaptador; aquí sólo
se le pregunta su contexto vigente (mismo objeto mientras nada cambie), así que
una pasada sin cambios no toca la ventana ni tira vistas en caché.

Los cambios de SUCURSAL los aplica `InstallationBranchFollower` (re-anclar la
estación); este seguidor sólo actúa sobre permisos y roles.
"""
from __future__ import annotations

import logging

from frontend.desktop.components.dialogs import MessageDialog
from frontend.desktop.shell.router.errors import NavigationDeniedError

logger = logging.getLogger("spj.session")


class SessionGrantFollower:
    def __init__(self, *, session_context, resolve_sidebar_items) -> None:
        self._session = session_context
        self._resolve_sidebar_items = resolve_sidebar_items
        self._window = None
        self._applied = None
        self._busy = False
        self._ended = False

    @property
    def enabled(self) -> bool:
        return callable(getattr(self._session, "current_context", None))

    def attach(self, window) -> None:
        self._window = window
        self._applied = window.router.current_context

    def sync(self) -> None:
        """Aplica al shell los permisos vigentes si cambiaron. Idempotente."""
        window = self._window
        if window is None or self._busy or self._ended or not self.enabled:
            return
        context = self._session.current_context()
        applied = self._applied
        if context is applied:
            return
        self._applied = context
        if applied is not None and (
                context.branch_id != applied.branch_id
                or (context.permissions == applied.permissions
                    and context.roles == applied.roles)):
            return
        self._busy = True
        try:
            self._apply(window, context)
        finally:
            self._busy = False

    def _apply(self, window, context) -> None:
        window.update_context(context)
        items = self._resolve_sidebar_items(context)
        if window.sidebar is not None:
            window.sidebar.set_items(items)
        logger.info("Menú y rutas recargados con los permisos vigentes de %s.",
                    context.user_name)
        if not getattr(self._session, "is_active", True):
            self._end(window, "Su cuenta ya no está activa.")
            return
        if window.router.current_route_still_allowed():
            return
        if items:
            try:
                window.navigate(items[0].route_id)
                MessageDialog.information(
                    window, "Permisos actualizados",
                    "Sus permisos cambiaron y ya no puede ver la pantalla que tenía abierta.")
                return
            except NavigationDeniedError:
                logger.warning("Ruta %s rechazada tras recargar permisos.", items[0].route_id)
        self._end(window, "Su usuario ya no tiene módulos disponibles.")

    def _end(self, window, reason: str) -> None:
        self._ended = True
        MessageDialog.warning(window, "Sesión", f"{reason}\n\nSe cerrará la sesión.")
        window.logout_requested.emit()


__all__ = ["SessionGrantFollower"]
