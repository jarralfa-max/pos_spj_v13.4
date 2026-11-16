"""Diálogo «Sesión bloqueada» (SDLC-ARQ-SESS-002, ui-ux §33).

Logo completo, usuario de la sesión, contraseña y dos salidas: desbloquear (el
MISMO usuario) o cerrar sesión. No se cierra con Esc ni con la X: la pantalla
sólo se libera por una de esas dos salidas. Sin lógica: la verificación la hace
`SessionLockController` con el servicio de aplicación.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QWidget

from frontend.desktop.components.branding import BrandLabel
from frontend.desktop.components.buttons import create_primary_button, create_secondary_button
from frontend.desktop.components.dialogs import StandardDialog
from frontend.desktop.components.text_inputs import PasswordInput
from frontend.desktop.themes.tokens import DialogMetrics, Spacing


class SessionLockDialog(StandardDialog):
    unlock_requested = pyqtSignal(str)
    logout_requested = pyqtSignal()

    def __init__(self, *, user_name: str, parent=None) -> None:
        super().__init__(parent, title="Sesión bloqueada", width=DialogMetrics.WIDTH_SM)
        self.setObjectName("sessionLockDialog")
        self.setWindowModality(Qt.ApplicationModal)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self._release = False

        self.content_layout().addWidget(BrandLabel(self))
        message = QLabel(f"La sesión de {user_name} está bloqueada.\n"
                         "Escriba su contraseña para continuar.", self)
        message.setTextFormat(Qt.PlainText)
        message.setWordWrap(True)
        self.content_layout().addWidget(message)
        self.password_input = PasswordInput(self, placeholder="Contraseña", keyboard_enabled=True)
        self.password_input.setAccessibleName("Contraseña")
        self.content_layout().addWidget(self.password_input)
        self.error_label = QLabel("", self)
        self.error_label.setProperty("role", "error")
        self.error_label.setTextFormat(Qt.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        self.content_layout().addWidget(self.error_label)

        self.unlock_button = create_primary_button(self, "Desbloquear")
        self.logout_button = create_secondary_button(self, "Cerrar sesión")
        row = QWidget(self)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.SM)
        layout.addStretch(1)
        layout.addWidget(self.logout_button)
        layout.addWidget(self.unlock_button)
        self.add_footer_widget(row)

        self.unlock_button.clicked.connect(self._on_unlock)
        self.password_input.returnPressed.connect(self._on_unlock)
        self.logout_button.clicked.connect(self.logout_requested.emit)

    def _on_unlock(self) -> None:
        self.unlock_requested.emit(self.password_input.value())

    def show_error(self, message: str) -> None:
        self.password_input.clear()
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))
        self.password_input.setFocus()

    def release(self) -> None:
        """Único cierre permitido: lo pide el controlador."""
        self._release = True
        self.password_input.clear()
        self.close()

    # Esc, la X y reject() no liberan la pantalla.
    def reject(self) -> None:
        if self._release:
            super().reject()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if not self._release:
            event.ignore()
            return
        super().closeEvent(event)


__all__ = ["SessionLockDialog"]
