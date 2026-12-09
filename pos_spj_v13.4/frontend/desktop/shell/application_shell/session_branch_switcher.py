"""«Cambiar sucursal» en el shell (SDLC-UI-016).

Une la acción de la barra superior, el diálogo y el caso de uso de backend
(`SwitchSessionBranchUseCase`, que verifica contraseña y alcance y audita). Si el
backend acepta, el contexto nuevo se aplica igual que al re-anclar la estación
(`InstallationBranchFollower.apply`): sesión compartida, router, barras y menú
se recalculan con los permisos de la sucursal destino. El anclaje no se toca.

Sólo se ofrece donde el backend lo permite (decisión 2026-12-08): estaciones
LOGISTICS, BACK_OFFICE o ADMIN. En una estación POS la acción no aparece.
"""
from __future__ import annotations

import logging

from frontend.desktop.components.dialogs import MessageDialog
from frontend.desktop.shell.application_shell.switch_branch_dialog import SwitchBranchDialog

logger = logging.getLogger("spj.session")


class SessionBranchSwitcher:
    def __init__(self, *, use_case, branch_follower) -> None:
        self._use_case = use_case
        self._follower = branch_follower
        self._window = None
        self._dialog: SwitchBranchDialog | None = None

    def attach(self, window) -> None:
        self._window = window

    def _context(self):
        return self._window.router.current_context

    def offered(self) -> bool:
        """¿La estación ofrece «Cambiar sucursal»? Lo decide el backend."""
        try:
            return bool(self._use_case.switch_offered())
        except Exception:  # noqa: BLE001 - sin respuesta legible no se ofrece
            logger.exception("No se pudo saber si esta estación ofrece cambiar sucursal.")
            return False

    def options(self):
        try:
            return self._use_case.available_branches(self._context())
        except Exception:  # noqa: BLE001 - sin opciones legibles la acción se apaga
            logger.exception("No se pudieron leer las sucursales alcanzables.")
            return ()

    def has_options(self) -> bool:
        return bool(self.options())

    def submit(self, branch_id, password: str) -> tuple[bool, str]:
        """`(True, aviso)` si la sesión ya opera en la sucursal destino."""
        context = self._context()
        result = self._use_case.execute(context, branch_id=str(branch_id or ""),
                                        password=password or "",
                                        workstation_id=context.workstation_id)
        if not result.ok:
            return False, result.message
        if result.context is context:
            return True, result.message
        ok, message = self._follower.apply(result.context, result.message)
        if not ok:
            # Sin módulos en la sucursal destino: la sesión no puede seguir.
            MessageDialog.information(self._window, "Cambiar sucursal", message)
            self._follower.end_session()
            return False, message
        self._window.refresh_branch_switch_action()
        return True, message

    def open_dialog(self) -> None:
        if not self.offered():
            MessageDialog.information(self._window, "Cambiar sucursal",
                                      "En esta estación no se puede cambiar de sucursal.")
            return
        context = self._context()
        options = [(o.id, o.name) for o in self.options()]
        if not options:
            MessageDialog.information(self._window, "Cambiar sucursal",
                                      "Su usuario no tiene acceso a otra sucursal.")
            return
        dialog = SwitchBranchDialog(user_name=context.user_name,
                                    current_branch=context.branch_name,
                                    branch_options=options, parent=self._window)
        self._dialog = dialog

        def on_switch(branch_id, password: str) -> None:
            ok, message = self.submit(branch_id, password)
            if ok:
                dialog.accept()
                MessageDialog.information(self._window, "Cambiar sucursal", message)
            elif self._dialog is dialog and dialog.isVisible():
                dialog.show_error(message)

        dialog.switch_requested.connect(on_switch)
        try:
            dialog.exec_()
        finally:
            self._dialog = None
            dialog.deleteLater()


__all__ = ["SessionBranchSwitcher"]
