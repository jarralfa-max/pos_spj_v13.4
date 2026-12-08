"""Diálogo «Cambiar sucursal» (SDLC-UI-016, ui-ux §22/§28/§33).

Diálogo institucional con logo: sucursal destino y contraseña del usuario de la
sesión. Sin lógica: quién puede pasar a qué sucursal y la verificación de la
contraseña los decide `SwitchSessionBranchUseCase` en backend; aquí sólo se
recogen los dos datos y se muestra el resultado.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QWidget

from frontend.desktop.components.branding import BrandLabel
from frontend.desktop.components.buttons import create_primary_button, create_secondary_button
from frontend.desktop.components.dialogs import StandardDialog
from frontend.desktop.components.searchable_combo import SearchableComboBox
from frontend.desktop.components.text_inputs import PasswordInput
from frontend.desktop.themes.tokens import DialogMetrics, Spacing


class SwitchBranchDialog(StandardDialog):
    switch_requested = pyqtSignal(object, str)  # (branch_id, password)

    def __init__(self, *, user_name: str, current_branch: str, branch_options=(),
                 parent=None) -> None:
        super().__init__(parent, title="Cambiar sucursal", width=DialogMetrics.WIDTH_SM)
        self.setObjectName("switchBranchDialog")
        self.setWindowModality(Qt.ApplicationModal)

        self.content_layout().addWidget(BrandLabel(self))
        message = QLabel(f"{user_name}, la sesión opera en «{current_branch}».\n"
                         "Elija la sucursal y escriba su contraseña para continuar. "
                         "La estación conserva su sucursal anclada.", self)
        message.setTextFormat(Qt.PlainText)
        message.setWordWrap(True)
        self.content_layout().addWidget(message)

        self.branch = SearchableComboBox(self, placeholder="Selecciona una sucursal…")
        self.branch.set_options(list(branch_options))
        self.branch.setAccessibleName("Sucursal destino")
        self.content_layout().addWidget(self.branch)

        self.password_input = PasswordInput(self, placeholder="Contraseña", keyboard_enabled=True)
        self.password_input.setAccessibleName("Contraseña")
        self.content_layout().addWidget(self.password_input)

        self.error_label = QLabel("", self)
        self.error_label.setProperty("role", "error")
        self.error_label.setTextFormat(Qt.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        self.content_layout().addWidget(self.error_label)

        self.switch_button = create_primary_button(self, "Cambiar")
        self.cancel_button = create_secondary_button(self, "Cancelar")
        row = QWidget(self)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.SM)
        layout.addStretch(1)
        layout.addWidget(self.cancel_button)
        layout.addWidget(self.switch_button)
        self.add_footer_widget(row)

        self.switch_button.clicked.connect(self._on_switch)
        self.password_input.returnPressed.connect(self._on_switch)
        self.cancel_button.clicked.connect(self.reject)

    def _on_switch(self) -> None:
        self.switch_requested.emit(self.branch.current_id(), self.password_input.value())

    def show_error(self, message: str) -> None:
        self.password_input.clear()
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))
        self.password_input.setFocus()


__all__ = ["SwitchBranchDialog"]
