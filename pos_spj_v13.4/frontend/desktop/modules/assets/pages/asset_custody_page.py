"""AssetCustodyPage (SDLC-ASSET-014) — rutas ``assets.custody`` y ``assets.loans``.

Quién tiene cada equipo. La página sólo presenta: asignar, devolver, prestar y
recibir un préstamo llaman al caso de uso por el presentador (que valida
permiso, alcance, empleado en RRHH y una sola custodia activa). Nada cambia de
estado sólo en la pantalla.
"""

from __future__ import annotations

from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from backend.application.assets.permissions import AssetPermissions
from frontend.desktop.components import (
    ColumnSpec,
    DateInput,
    FormDialog,
    MessageDialog,
    PageHeader,
    SearchableComboBox,
    StandardTable,
    ViewState,
    create_primary_button,
    create_secondary_button,
    create_state_widget,
)
from frontend.desktop.components.icons import Icons
from frontend.desktop.themes.tokens import Spacing

_CONDITIONS = (("", "Sin cambio"), ("NEW", "Nuevo"), ("GOOD", "Bueno"), ("FAIR", "Regular"),
               ("POOR", "Malo"), ("DAMAGED", "Dañado"), ("UNUSABLE", "Inservible"))


class _AssignDialog(FormDialog):
    """Elige activo disponible y empleado de RRHH (y, para préstamo, fecha de regreso)."""

    def __init__(self, presenter, parent=None, *, loan: bool) -> None:
        super().__init__(parent, title="Prestar activo" if loan else "Asignar activo")
        self.asset = SearchableComboBox(self, placeholder="Activo disponible")
        self.asset.set_options(presenter.available_assets())
        self.asset.setAccessibleName("Activo")
        self.employee = SearchableComboBox(self, placeholder="Empleado (RR. HH.)")
        self.employee.set_options(presenter.search_employees(""))
        self.employee.setAccessibleName("Empleado")
        self.form.addRow("Activo", self.asset)
        self.form.addRow("Empleado", self.employee)
        self.due = None
        if loan:
            self.due = DateInput(self)
            self.due.setAccessibleName("Fecha de regreso")
            self.form.addRow("Regresa el", self.due)
        self.add_button_box(ok_text="Prestar" if loan else "Asignar")


class AssetCustodyPage(QWidget):
    def __init__(self, presenter, parent=None, *, loans: bool = False) -> None:
        super().__init__(parent)
        self._presenter = presenter
        self._loans = loans
        self._loaded = False
        self.setObjectName("assetLoansPage" if loans else "assetCustodyPage")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Spacing.MD)
        root.addWidget(PageHeader(
            self, title="Préstamos" if loans else "Custodia",
            subtitle=("Préstamos temporales activos y vencidos." if loans
                      else "Quién tiene cada equipo hoy."),
            icon=Icons.RETURN if loans else Icons.LOCK, compact=True))

        actions = QHBoxLayout()
        create_perm = AssetPermissions.LOAN_CREATE if loans else AssetPermissions.ASSIGN
        back_perm = AssetPermissions.LOAN_RETURN if loans else AssetPermissions.RETURN
        self.new_button = create_primary_button(
            self, "Prestar" if loans else "Asignar",
            "Registra un préstamo" if loans else "Asigna un activo disponible a un empleado")
        self.new_button.clicked.connect(self._new)
        self.new_button.setVisible(presenter.can(create_perm))
        self.return_button = create_secondary_button(
            self, "Recibir devolución" if loans else "Devolver",
            "Cierra la custodia o el préstamo seleccionado")
        self.return_button.clicked.connect(self._return_selected)
        self.return_button.setVisible(presenter.can(back_perm))
        actions.addWidget(self.new_button)
        actions.addWidget(self.return_button)
        actions.addStretch(1)
        root.addLayout(actions)

        self._status = QLabel("", self)
        self._status.setWordWrap(True)
        self._status.hide()
        root.addWidget(self._status)

        columns = [ColumnSpec("Folio"), ColumnSpec("Activo"), ColumnSpec("Tiene"),
                   ColumnSpec("Sucursal"), ColumnSpec("Desde", "date")]
        if loans:
            columns += [ColumnSpec("Regresa", "date"), ColumnSpec("Vencido")]
        self._table = StandardTable(columns, self)
        self._table.setAccessibleName("Préstamos activos" if loans else "Custodias activas")
        self._empty = create_state_widget(
            ViewState.EMPTY, self,
            message="No hay préstamos activos" if loans else "No hay custodias activas")
        root.addWidget(self._table, stretch=1)
        root.addWidget(self._empty)
        self._asset_by_row: dict[str, str] = {}

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def reload(self) -> None:
        try:
            rows = (self._presenter.loan_rows() if self._loans
                    else self._presenter.custody_rows())
        except Exception as exc:  # una página siempre muestra algo
            self._show_status(f"No fue posible cargar: {exc}", error=True)
            return
        data = []
        for row in rows:
            values = [row.asset_number, row.asset_name, row.holder_name,
                      row.branch_name or "—", row.since]
            if self._loans:
                values += [row.expected_return_at or "", "Sí" if row.overdue else "No"]
            data.append(values)
        self._asset_by_row = {row.id: row.asset_id for row in rows}
        self._table.load_rows(data, row_ids=[row.id for row in rows])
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
            MessageDialog.warning(self, "Activos", result.message)

    def _new(self) -> None:
        dialog = _AssignDialog(self._presenter, self, loan=self._loans)
        try:
            if dialog.exec_() != QDialog.Accepted:
                return
            asset_id, employee_id = dialog.asset.current_id(), dialog.employee.current_id()
            if not asset_id or not employee_id:
                MessageDialog.warning(self, "Activos", "Elige el activo y el empleado.")
                return
            if self._loans:
                result = self._presenter.run_command(
                    "loan_asset", asset_id, borrower_employee_id=employee_id,
                    expected_return_at=dialog.due.date_value())
            else:
                result = self._presenter.run_command("assign_asset", asset_id,
                                                     employee_id=employee_id)
        finally:
            dialog.deleteLater()
        self._apply(result)

    def _return_selected(self) -> None:
        row_id = self._table.selected_row_id()
        if not row_id:
            MessageDialog.information(self, "Activos", "Selecciona una fila.")
            return
        labels = [label for _, label in _CONDITIONS]
        chosen, accepted = FormDialog.get_item(self, "Devolución", "Condición al regresar",
                                               labels)
        if not accepted:
            return
        condition = dict((label, code) for code, label in _CONDITIONS).get(chosen) or None
        asset_id = self._asset_by_row[row_id]
        if self._loans:
            result = self._presenter.run_command("return_loaned_asset", asset_id,
                                                 condition_in=condition)
        else:
            result = self._presenter.run_command("return_asset", asset_id,
                                                 condition=condition)
        self._apply(result)

