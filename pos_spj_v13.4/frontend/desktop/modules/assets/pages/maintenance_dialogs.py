"""Formularios y acciones de órdenes de trabajo (§95, §98; SDLC-ASSET-018).

Cada acción llama al caso de uso por el presentador (permiso, alcance,
segregación de funciones y transiciones válidas se deciden en el backend); la
pantalla nunca cambia el estado por su cuenta. Mover una tarjeta del tablero
entra por ``run_move`` y termina en el mismo caso de uso que el menú.

Secciones del formulario de §98 con respaldo hoy: activo, tipo, problema,
prioridad, tareas, costo estimado y notas; fecha, asignación y proveedor se
capturan al asignar. Refacciones: SDLC-ASSET-020 (Inventario).
"""

from __future__ import annotations

from PyQt5.QtWidgets import QDialog, QLabel

from backend.application.assets.permissions import AssetPermissions
from frontend.desktop.components import (
    DateInput,
    DecimalInput,
    FormDialog,
    IntegerInput,
    MessageDialog,
    SearchableComboBox,
    StandardCheckBox,
    StandardComboBox,
    StandardLineEdit,
    StandardTextArea,
)

_TYPES = (("CORRECTIVE", "Correctivo"), ("EMERGENCY", "Emergencia"),
          ("INSPECTION", "Inspección"), ("CALIBRATION", "Calibración"),
          ("SAFETY", "Seguridad"), ("WARRANTY", "Garantía"))
_PRIORITIES = (("", "Según la criticidad del activo"), ("LOW", "Baja"), ("MEDIUM", "Media"),
               ("HIGH", "Alta"), ("CRITICAL", "Crítica"))

#: Columna destino del tablero → acción (caso de uso) que la produce.
MOVE_ACTIONS = {
    "APPROVED": "approve_work_order",
    "SCHEDULED": "assign_work_order",
    "ASSIGNED": "assign_work_order",
    "IN_PROGRESS": "start_work_order",
    "PAUSED": "pause_work_order",
    "WAITING_PARTS": "wait_parts",
    "WAITING_PROVIDER": "wait_provider",
    "COMPLETED": "complete_work_order",
}

#: (acción, etiqueta, permiso) del menú de cada orden.
ACTIONS = (
    ("approve_work_order", "Aprobar", AssetPermissions.WORK_ORDER_APPROVE),
    ("assign_work_order", "Asignar…", AssetPermissions.WORK_ORDER_ASSIGN),
    ("start_work_order", "Iniciar / reanudar", AssetPermissions.WORK_ORDER_START),
    ("pause_work_order", "Pausar", AssetPermissions.WORK_ORDER_PAUSE),
    ("wait_parts", "Esperar refacciones", AssetPermissions.WORK_ORDER_PAUSE),
    ("wait_provider", "Esperar proveedor", AssetPermissions.WORK_ORDER_PAUSE),
    ("complete_work_order", "Completar…", AssetPermissions.WORK_ORDER_COMPLETE),
    ("close_work_order", "Cerrar", AssetPermissions.WORK_ORDER_CLOSE),
    ("cancel_work_order", "Cancelar…", AssetPermissions.WORK_ORDER_CANCEL),
)


def _combo(parent, options, name: str) -> StandardComboBox:
    combo = StandardComboBox(parent, accessible_name=name)
    for value, label in options:
        combo.addItem(label, value)
    return combo


class WorkOrderDialog(FormDialog):
    """Orden correctiva (u otra no preventiva: las preventivas nacen de un plan)."""

    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent, title="Nueva orden de trabajo")
        self.asset = SearchableComboBox(self, placeholder="Activo")
        self.asset.set_options(presenter.work_order_assets())
        self.asset.setAccessibleName("Activo")
        self.kind = _combo(self, _TYPES, "Tipo de mantenimiento")
        self.issue = StandardTextArea(self, placeholder="¿Qué falla o qué se necesita?")
        self.issue.setAccessibleName("Problema u objetivo")
        self.priority = _combo(self, _PRIORITIES, "Prioridad")
        self.tasks = StandardTextArea(self, placeholder="Una tarea por renglón")
        self.tasks.setAccessibleName("Tareas")
        self.notes = StandardTextArea(self, placeholder="Notas")
        self.notes.setAccessibleName("Notas")
        self.form.addRow("Activo", self.asset)
        self.form.addRow("Tipo", self.kind)
        self.form.addRow("Problema / objetivo", self.issue)
        self.form.addRow("Prioridad", self.priority)
        self.form.addRow("Tareas", self.tasks)
        self.cost = None
        if presenter.can(AssetPermissions.MAINTENANCE_COST_EDIT):
            self.cost = DecimalInput(self, precision=2, minimum="0", nullable=True)
            self.cost.setAccessibleName("Costo estimado")
            self.form.addRow("Costo estimado", self.cost)
        self.form.addRow("Notas", self.notes)
        self.form.addRow("", QLabel("Las refacciones se solicitan a Inventario.", self))
        self.add_button_box(ok_text="Crear orden")

    def values(self) -> dict:
        data = {
            "reported_issue": self.issue.value(),
            "maintenance_type": self.kind.currentData(),
            "priority": self.priority.currentData() or None,
            "description": self.notes.value(),
            "tasks": [line.strip() for line in self.tasks.value().splitlines() if line.strip()],
        }
        if self.cost is not None and self.cost.text().strip():
            data["estimated_cost"] = str(self.cost.decimal_value())
        return data


class AssignDialog(FormDialog):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent, title="Asignar orden de trabajo")
        self.date = DateInput(self)
        self.date.setAccessibleName("Fecha programada")
        self.technician = SearchableComboBox(self, placeholder="Técnico (RRHH)")
        self.technician.set_options(presenter.maintenance_technicians(""))
        self.technician.setAccessibleName("Técnico")
        self.supplier = SearchableComboBox(self, placeholder="Proveedor externo (Compras)")
        self.supplier.set_options(presenter.maintenance_suppliers(""))
        self.supplier.setAccessibleName("Proveedor")
        self.warranty = StandardCheckBox("Atiende la garantía", self)
        self.form.addRow("Fecha", self.date)
        self.form.addRow("Técnico", self.technician)
        self.form.addRow("Proveedor", self.supplier)
        self.form.addRow("", self.warranty)
        self.add_button_box(ok_text="Asignar")

    def values(self) -> dict:
        return {"scheduled_at": self.date.date_value().isoformat(),
                "employee_id": self.technician.current_id() or None,
                "supplier_id": self.supplier.current_id() or None,
                "under_warranty": self.warranty.isChecked()}


class CompleteDialog(FormDialog):
    def __init__(self, presenter, pending_tasks, parent=None) -> None:
        super().__init__(parent, title="Completar orden de trabajo")
        self.task_checks = []
        for task_id, description in pending_tasks:
            check = StandardCheckBox(description, self)
            self.task_checks.append((task_id, check))
            self.form.addRow("Tarea" if len(self.task_checks) == 1 else "", check)
        self.resolution = StandardTextArea(self, placeholder="¿Qué se hizo?")
        self.resolution.setAccessibleName("Resolución")
        self.root_cause = StandardLineEdit(self)
        self.root_cause.setAccessibleName("Causa raíz")
        self.downtime = IntegerInput(self, minimum=0)
        self.downtime.setAccessibleName("Minutos fuera de servicio")
        self.form.addRow("Resolución", self.resolution)
        self.form.addRow("Causa raíz", self.root_cause)
        self.form.addRow("Minutos fuera de servicio", self.downtime)
        self.cost = None
        if presenter.can(AssetPermissions.MAINTENANCE_COST_EDIT):
            self.cost = DecimalInput(self, precision=2, minimum="0", nullable=True)
            self.cost.setAccessibleName("Costo real")
            self.form.addRow("Costo real", self.cost)
        self.add_button_box(ok_text="Completar")

    def done_task_ids(self) -> list[str]:
        return [task_id for task_id, check in self.task_checks if check.isChecked()]

    def skipped_task_ids(self) -> list[str]:
        return [task_id for task_id, check in self.task_checks if not check.isChecked()]

    def values(self) -> dict:
        data = {"resolution": self.resolution.value(), "root_cause": self.root_cause.text(),
                "downtime_minutes": int(self.downtime.value()) or None}
        if self.cost is not None and self.cost.text().strip():
            data["actual_cost"] = str(self.cost.decimal_value())
        return data


class MeterReadingDialog(FormDialog):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent, title="Registrar lectura de medidor")
        self.meter = SearchableComboBox(self, placeholder="Medidor")
        self.meter.set_options(presenter.asset_meters())
        self.meter.setAccessibleName("Medidor")
        self.reading = DecimalInput(self, precision=2, minimum="0")
        self.reading.setAccessibleName("Lectura")
        self.notes = StandardLineEdit(self)
        self.notes.setAccessibleName("Notas")
        self.form.addRow("Medidor", self.meter)
        self.form.addRow("Lectura", self.reading)
        self.form.addRow("Notas", self.notes)
        self.add_button_box(ok_text="Registrar")


def run_action(page, presenter, action: str, work_order_id: str):
    """Ejecuta una acción del menú o de mover tarjeta; devuelve el resultado o None
    si el usuario la canceló."""
    if action == "assign_work_order":
        dialog = AssignDialog(presenter, page)
        accepted = dialog.exec_() == QDialog.Accepted
        values = dialog.values()
        dialog.deleteLater()
        if not accepted:
            return None
        return presenter.run_command(action, work_order_id, **values)
    if action == "wait_parts":
        return presenter.run_command("pause_work_order", work_order_id, waiting_for="PARTS")
    if action == "wait_provider":
        return presenter.run_command("pause_work_order", work_order_id, waiting_for="PROVIDER")
    if action == "cancel_work_order":
        reason, accepted = FormDialog.get_text(page, "Cancelar orden", "Motivo")
        if not accepted:
            return None
        return presenter.run_command(action, work_order_id, reason=reason)
    if action == "complete_work_order":
        return _complete(page, presenter, work_order_id)
    return presenter.run_command(action, work_order_id)


def _complete(page, presenter, work_order_id: str):
    dialog = CompleteDialog(presenter, presenter.work_order_pending_tasks(work_order_id), page)
    accepted = dialog.exec_() == QDialog.Accepted
    done, skipped, values = dialog.done_task_ids(), dialog.skipped_task_ids(), dialog.values()
    dialog.deleteLater()
    if not accepted:
        return None
    for task_id in done:
        result = presenter.run_command("complete_work_order_task", task_id)
        if not result.success:
            return result
    if skipped:
        reason, ok = FormDialog.get_text(
            page, "Tareas sin hacer", f"Motivo para omitir {len(skipped)} tarea(s)")
        if not ok:
            return None
        for task_id in skipped:
            result = presenter.run_command("complete_work_order_task", task_id, skip=True,
                                           reason=reason)
            if not result.success:
                return result
    return presenter.run_command("complete_work_order", work_order_id, **values)


def create_work_order(page, presenter):
    dialog = WorkOrderDialog(presenter, page)
    accepted = dialog.exec_() == QDialog.Accepted
    asset_id, values = dialog.asset.current_id(), dialog.values()
    dialog.deleteLater()
    if not accepted:
        return None
    if not asset_id:
        MessageDialog.warning(page, "Órdenes de trabajo", "Elige el activo.")
        return None
    return presenter.run_command("create_corrective_work_order", asset_id, **values)


def record_meter_reading(page, presenter):
    dialog = MeterReadingDialog(presenter, page)
    accepted = dialog.exec_() == QDialog.Accepted
    meter_id = dialog.meter.current_id()
    reading, notes = str(dialog.reading.decimal_value()), dialog.notes.text()
    dialog.deleteLater()
    if not accepted:
        return None
    if not meter_id:
        MessageDialog.warning(page, "Medidores", "Elige el medidor.")
        return None
    return presenter.run_command("record_meter_reading", meter_id, reading=reading,
                                 notes=notes)
