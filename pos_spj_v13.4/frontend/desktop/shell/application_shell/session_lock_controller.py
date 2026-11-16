"""Bloqueo de pantalla y vencimiento de la sesión en el shell (SDLC-ARQ-SESS-002).

Servicio de fondo de la ventana (lo arranca y lo detiene el supervisor, así que
el cierre de sesión lo apaga y quita su filtro de eventos):

- cada pulsación o clic dentro de la aplicación cuenta como actividad (como
  mucho una escritura cada `ACTIVITY_THROTTLE_SECONDS`);
- cada `CHECK_INTERVAL_MS` pregunta al servicio de aplicación si la sesión debe
  bloquearse por inactividad o ya venció;
- «Bloquear sesión» (menú Archivo y menú de usuario) bloquea al momento.

Bloqueada: se oculta el contenido de la ventana y se muestra el diálogo con el
logo; sólo la contraseña del MISMO usuario la libera, o cerrar sesión. Vencida:
se avisa y se cierra la sesión (vuelve al login). La caja y el turno no se tocan.
"""
from __future__ import annotations

import logging
import time

from PyQt5.QtCore import QEvent, QObject, QTimer
from PyQt5.QtWidgets import QApplication

from backend.application.security.session_lock import SessionLockState
from frontend.desktop.components.dialogs import MessageDialog
from frontend.desktop.shell.application_shell.session_lock_dialog import SessionLockDialog

logger = logging.getLogger("spj.session")

CHECK_INTERVAL_MS = 15 * 1000
ACTIVITY_THROTTLE_SECONDS = 30.0
_ACTIVITY_EVENTS = frozenset({QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.Wheel,
                              QEvent.TouchBegin})


class SessionLockController(QObject):
    def __init__(self, *, service, session_id: str, user_name: str, workstation_id: str = "",
                 clock=time.monotonic) -> None:
        super().__init__()
        self._service = service
        self._session_id = session_id
        self._user_name = user_name
        self._workstation_id = workstation_id
        self._clock = clock
        self._window = None
        self._dialog: SessionLockDialog | None = None
        self._timer: QTimer | None = None
        self._active = False
        self._last_activity_record: float | None = None
        self._ended = False

    # -- BackgroundService --------------------------------------------------------
    @property
    def is_active(self) -> bool:
        return self._active

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.setInterval(CHECK_INTERVAL_MS)
            self._timer.timeout.connect(self.check)
        self._timer.start()

    def stop(self) -> None:
        self._active = False
        if self._timer is not None:
            self._timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._close_dialog()

    # -- shell ---------------------------------------------------------------------
    def attach(self, window) -> None:
        self._window = window

    @property
    def is_locked(self) -> bool:
        return self._dialog is not None

    @property
    def dialog(self) -> SessionLockDialog | None:
        return self._dialog

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if self._active and self._dialog is None and event.type() in _ACTIVITY_EVENTS:
            now = self._clock()
            if self._last_activity_record is None \
                    or now - self._last_activity_record >= ACTIVITY_THROTTLE_SECONDS:
                self._last_activity_record = now
                try:
                    self._service.record_activity(self._session_id)
                except Exception:  # noqa: BLE001 - registrar actividad no tumba la interfaz
                    logger.exception("No se pudo registrar la actividad de la sesión.")
        return False

    def check(self) -> SessionLockState:
        if self._ended:
            return SessionLockState.EXPIRED
        try:
            state = self._service.evaluate(self._session_id)
        except Exception:  # noqa: BLE001 - una pasada fallida no bloquea ni desbloquea
            logger.exception("No se pudo evaluar la sesión.")
            return SessionLockState.ACTIVE
        self._apply(state)
        return state

    def lock_now(self) -> SessionLockState:
        state = self._service.lock(self._session_id)
        self._apply(state)
        return state

    def try_unlock(self, password: str) -> bool:
        result = self._service.unlock(self._session_id, password=password,
                                      workstation_id=self._workstation_id)
        if result.ok:
            self._last_activity_record = self._clock()
            self._close_dialog()
            return True
        if result.state is SessionLockState.EXPIRED:
            self._expire()
            return False
        if self._dialog is not None:
            self._dialog.show_error(result.message)
        return False

    def _apply(self, state: SessionLockState) -> None:
        if state is SessionLockState.LOCKED:
            self._show_dialog()
        elif state is SessionLockState.EXPIRED:
            self._expire()

    def _show_dialog(self) -> None:
        if self._dialog is not None:
            return
        window = self._window
        dialog = SessionLockDialog(user_name=self._user_name, parent=window)
        dialog.unlock_requested.connect(self.try_unlock)
        dialog.logout_requested.connect(self._logout)
        self._dialog = dialog
        content = window.centralWidget() if window is not None else None
        if content is not None:
            content.setVisible(False)
        logger.info("Pantalla bloqueada: %s.", self._user_name)
        dialog.show()
        dialog.password_input.setFocus()

    def _close_dialog(self) -> None:
        dialog, self._dialog = self._dialog, None
        if dialog is None:
            return
        dialog.release()
        dialog.deleteLater()
        content = self._window.centralWidget() if self._window is not None else None
        if content is not None:
            content.setVisible(True)

    def _expire(self) -> None:
        if self._ended:
            return
        self._ended = True
        self._close_dialog()
        MessageDialog.information(self._window, "Sesión vencida",
                                  "La sesión llegó a su límite de tiempo. Inicie sesión de nuevo.")
        self._logout()

    def _logout(self) -> None:
        self._ended = True
        self._close_dialog()
        if self._window is not None:
            self._window.logout_requested.emit()


__all__ = ["SessionLockController"]
