"""AssetTransfersPage (SDLC-ASSET-015) — ruta ``assets.transfers``.

Solicitar, aprobar, preparar, enviar, recibir, rechazar y cancelar llaman al
caso de uso por el presentador (permiso, alcance sobre las dos sucursales y
segregación de funciones se validan en el backend). La pantalla no cambia el
estado por su cuenta.
"""

from __future__ import annotations

from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from backend.application.assets.permissions import AssetPermissions
from frontend.desktop.components import (
    ColumnSpec,
    FormDialog,
    MessageDialog,
    PageHeader,
    SearchableComboBox,
    StandardLineEdit,
    StandardTable,
    ViewState,
    create_primary_button,
    create_secondary_button,
    create_state_widget,
)
from frontend.desktop.components.icons import Icons
from frontend.desktop.themes.tokens import Spacing

#: (caso de uso, etiqueta, permiso, pide motivo)
_STEPS = (
    ("approve_transfer", "Aprobar", AssetPermissions.TRANSFER_APPROVE, False),
    ("prepare_transfer", "Preparar", AssetPermissions.TRANSFER_PREPARE, False),
    ("ship_transfer", "Enviar", AssetPermissions.TRANSFER_SHIP, False),
    ("receive_transfer", "Recibir", AssetPermissions.TRANSFER_RECEIVE, False),
    ("reject_transfer", "Rechazar", AssetPermissions.TRANSFER_REJECT, True),
    ("cancel_transfer", "Cancelar", AssetPermissions.TRANSFER_CANCEL, True),
)


class _RequestDialog(FormDialog):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent, title="Solicitar transferencia")
        self.asset = SearchableComboBox(self, placeholder="Activo")
        self.asset.set_options(presenter.transferable_assets())
        self.asset.setAccessibleName("Activo")
        self.destination = SearchableComboBox(self, placeholder="Sucursal de destino")
        self.destination.set_options(presenter.transfer_destinations())
        self.destination.setAccessibleName("Sucursal de destino")
        self.notes = StandardLineEdit(self)
        self.notes.setAccessibleName("Notas")
        self.form.addRow("Activo", self.asset)
        self.form.addRow("Destino", self.destination)
        self.form.addRow("Notas", self.notes)
        self.add_button_box(ok_text="Solicitar")


class AssetTransfersPage(QWidget):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("assetTransfersPage")
        self._presenter = presenter
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Spacing.MD)
        root.addWidget(PageHeader(
            self, title="Transferencias",
            subtitle="Movimiento de activos entre sucursales: solicitar, aprobar, enviar y recibir.",
            icon=Icons.TRANSFERS, compact=True))

        actions = QHBoxLayout()
        self.request_button = create_primary_button(
            self, "Solicitar", "Solicita mover un activo a otra sucursal")
        self.request_button.clicked.connect(self._request)
        self.request_button.setVisible(presenter.can(AssetPermissions.TRANSFER_REQUEST))
        actions.addWidget(self.request_button)
        self.step_buttons = {}
        for name, label, permission, needs_reason in _STEPS:
            button = create_secondary_button(self, label, f"{label} la transferencia seleccionada")
            button.clicked.connect(
                lambda _checked=False, n=name, r=needs_reason, t=label: self._step(n, t, r))
            button.setVisible(presenter.can(permission))
            self.step_buttons[name] = button
            actions.addWidget(button)
        actions.addStretch(1)
        root.addLayout(actions)

        self._status = QLabel("", self)
        self._status.setWordWrap(True)
        self._status.hide()
        root.addWidget(self._status)

        self._table = StandardTable(
            [ColumnSpec("Folio"), ColumnSpec("Activo"), ColumnSpec("Origen"),
             ColumnSpec("Destino"), ColumnSpec("Estado"), ColumnSpec("Solicitó"),
             ColumnSpec("Fecha", "date")], self)
        self._table.setAccessibleName("Transferencias de activos")
        self._empty = create_state_widget(ViewState.EMPTY, self,
                                          message="No hay transferencias de activos")
        root.addWidget(self._table, stretch=1)
        root.addWidget(self._empty)

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def reload(self) -> None:
        try:
            rows = self._presenter.transfer_rows()
        except Exception as exc:  # una página siempre muestra algo
            self._show_status(f"No fue posible cargar las transferencias: {exc}", error=True)
            return
        data = [[r.asset_number, r.asset_name, r.source_branch_name, r.destination_branch_name,
                 r.status_label + (" (regresa al origen)" if r.returns_to_source else ""),
                 r.requested_by_name, r.requested_at] for r in rows]
        self._table.load_rows(data, row_ids=[r.id for r in rows])
        self._table.setVisible(bool(data))
        self._empty.setVisible(not data)
        self._loaded = True

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self._status.setText(text)
        self._status.setProperty("state", "ERROR" if error else "SUCCESS")
        self._status.show()

    def _apply(self, result) -> None:
        if result.success:
            self._show_status(result.message)
            self.reload()
        else:
            MessageDialog.warning(self, "Transferencias", result.message)

    def _request(self) -> None:
        dialog = _RequestDialog(self._presenter, self)
        try:
            if dialog.exec_() != QDialog.Accepted:
                return
            asset_id, destination = dialog.asset.current_id(), dialog.destination.current_id()
            notes = dialog.notes.text()
        finally:
            dialog.deleteLater()
        if not asset_id or not destination:
            MessageDialog.warning(self, "Transferencias", "Elige el activo y el destino.")
            return
        self._apply(self._presenter.run_command(
            "request_transfer", asset_id, destination_branch_id=destination, notes=notes))

    def _step(self, name: str, label: str, needs_reason: bool) -> None:
        transfer_id = self._table.selected_row_id()
        if not transfer_id:
            MessageDialog.information(self, "Transferencias", "Selecciona una transferencia.")
            return
        reason = ""
        if needs_reason:
            reason, accepted = FormDialog.get_text(self, label, "Motivo")
            if not accepted:
                return
        self._apply(self._presenter.run_command(name, transfer_id, reason=reason))
