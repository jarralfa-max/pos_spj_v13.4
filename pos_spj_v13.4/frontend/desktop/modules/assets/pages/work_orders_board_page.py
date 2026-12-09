"""WorkOrdersBoardPage (route ``assets.maintenance.work_orders``; §95, SDLC-ASSET-018).

Tablero de órdenes de trabajo con tres vistas — Kanban, Tabla y Calendario — y
el formulario de nueva orden (§98). Mover una tarjeta a otra columna (arrastrar
y soltar) o elegir una acción del menú llama al caso de uso por el presentador;
el estado nunca cambia sólo en la pantalla: si el backend rechaza el paso, la
tarjeta se queda donde estaba y se explica por qué.
"""

from __future__ import annotations

from PyQt5.QtCore import QMimeData, Qt
from PyQt5.QtGui import QDrag
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from backend.application.assets.permissions import AssetPermissions
from backend.domain.assets.enums import MaintenanceWorkOrderStatus
from frontend.desktop.components import (
    ColumnSpec,
    MessageDialog,
    PageHeader,
    StandardTable,
    Tabs,
    ViewState,
    create_primary_button,
    create_secondary_button,
    create_state_widget,
)
from frontend.desktop.components.icons import Icons
from frontend.desktop.modules.assets.pages.maintenance_agenda_page import AgendaView
from frontend.desktop.modules.assets.pages.maintenance_dialogs import (
    ACTIONS,
    MOVE_ACTIONS,
    create_work_order,
    record_meter_reading,
    run_action,
)
from frontend.desktop.themes.tokens import Spacing

_MIME = "application/x-spj-work-order"

_COLUMN_ORDER = (
    MaintenanceWorkOrderStatus.REQUESTED, MaintenanceWorkOrderStatus.APPROVED,
    MaintenanceWorkOrderStatus.SCHEDULED, MaintenanceWorkOrderStatus.ASSIGNED,
    MaintenanceWorkOrderStatus.IN_PROGRESS, MaintenanceWorkOrderStatus.PAUSED,
    MaintenanceWorkOrderStatus.WAITING_PARTS, MaintenanceWorkOrderStatus.WAITING_PROVIDER,
    MaintenanceWorkOrderStatus.COMPLETED,
)
_COLUMN_LABELS = {
    MaintenanceWorkOrderStatus.REQUESTED: "Solicitadas",
    MaintenanceWorkOrderStatus.APPROVED: "Aprobadas",
    MaintenanceWorkOrderStatus.SCHEDULED: "Programadas",
    MaintenanceWorkOrderStatus.ASSIGNED: "Asignadas",
    MaintenanceWorkOrderStatus.IN_PROGRESS: "En proceso",
    MaintenanceWorkOrderStatus.PAUSED: "En pausa",
    MaintenanceWorkOrderStatus.WAITING_PARTS: "Esperando refacciones",
    MaintenanceWorkOrderStatus.WAITING_PROVIDER: "Esperando proveedor",
    MaintenanceWorkOrderStatus.COMPLETED: "Completadas (por cerrar)",
}


def _action_menu(page, work_order_id: str, parent) -> QMenu:
    menu = QMenu(parent)
    for action, label, permission in ACTIONS:
        if page.presenter.can(permission):
            menu.addAction(label, lambda a=action: page.run(a, work_order_id))
    return menu


class _WorkOrderCard(QFrame):
    def __init__(self, row, page, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("assetsWorkOrderCard")
        self.setFrameShape(QFrame.StyledPanel)
        self.work_order_id = row.id
        self.setAccessibleName(f"Orden de trabajo {row.work_order_number}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.SM, Spacing.SM, Spacing.SM, Spacing.SM)
        layout.setSpacing(2)
        layout.addWidget(QLabel(row.work_order_number, self))
        layout.addWidget(QLabel(f"{row.asset_number} · {row.asset_name}", self))
        layout.addWidget(QLabel(f"Prioridad: {row.priority_label}", self))
        if row.due_date:
            layout.addWidget(QLabel(f"Vence: {row.due_date}", self))
        if row.indicator_label:
            indicator = QLabel(row.indicator_label, self)
            indicator.setProperty("state", "WARNING")
            layout.addWidget(indicator)
        if row.assigned_name and row.assigned_name != "—":
            layout.addWidget(QLabel(row.assigned_name, self))
        actions = create_secondary_button(self, "Acciones",
                                          f"Acciones de {row.work_order_number}")
        actions.setMenu(_action_menu(page, row.id, actions))
        layout.addWidget(actions)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 — API de Qt
        if event.buttons() & Qt.LeftButton:
            mime = QMimeData()
            mime.setData(_MIME, self.work_order_id.encode("utf-8"))
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.exec_(Qt.MoveAction)
            return
        super().mouseMoveEvent(event)


class _BoardColumn(QFrame):
    def __init__(self, status: MaintenanceWorkOrderStatus, page, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("assetsWorkOrderColumn")
        self.setAccessibleName(_COLUMN_LABELS[status])
        self.setAcceptDrops(True)
        self._status = status
        self._page = page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Spacing.SM, Spacing.SM, Spacing.SM, Spacing.SM)
        layout.setSpacing(Spacing.SM)
        self._title = QLabel(_COLUMN_LABELS[status], self)
        layout.addWidget(self._title)
        self._cards_layout = QVBoxLayout()
        self._cards_layout.setSpacing(Spacing.SM)
        layout.addLayout(self._cards_layout)
        layout.addStretch(1)

    def set_work_orders(self, rows: list) -> None:
        while self._cards_layout.count():
            item = self._cards_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for row in rows:
            self._cards_layout.addWidget(_WorkOrderCard(row, self._page, self))

    def dragEnterEvent(self, event) -> None:  # noqa: N802 — API de Qt
        if event.mimeData().hasFormat(_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 — API de Qt
        work_order_id = bytes(event.mimeData().data(_MIME)).decode("utf-8")
        event.acceptProposedAction()
        self._page.move_to(work_order_id, self._status.value)


class WorkOrdersBoardPage(QWidget):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("workOrdersBoardPage")
        self.presenter = presenter
        self._presenter = presenter
        self._loaded = False
        self._rows: dict[str, object] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Spacing.MD)
        root.addWidget(PageHeader(
            self, title="Órdenes de trabajo",
            subtitle="Arrastra una orden a otra columna o usa sus acciones: cada paso lo "
                     "valida el sistema (permisos, aprobación y orden de las etapas).",
            icon=Icons.MAINTENANCE, compact=True))

        bar = QHBoxLayout()
        self.new_button = create_primary_button(self, "Nueva orden",
                                                "Crea una orden de trabajo correctiva")
        self.new_button.clicked.connect(self._new)
        self.new_button.setVisible(presenter.can(AssetPermissions.WORK_ORDER_CREATE))
        self.reading_button = create_secondary_button(self, "Registrar lectura",
                                                      "Captura la lectura de un medidor")
        self.reading_button.clicked.connect(self._reading)
        self.reading_button.setVisible(presenter.can(AssetPermissions.WORK_ORDER_START))
        bar.addWidget(self.new_button)
        bar.addWidget(self.reading_button)
        bar.addStretch(1)
        root.addLayout(bar)

        self._status = QLabel("", self)
        self._status.setObjectName("workOrdersBoardStatus")
        self._status.setWordWrap(True)
        self._status.hide()
        root.addWidget(self._status)

        self._empty = create_state_widget(
            ViewState.EMPTY, self, message="No hay órdenes de trabajo abiertas")
        root.addWidget(self._empty)
        self._empty.hide()

        self.tabs = Tabs(self)
        self.tabs.setAccessibleName("Vistas de órdenes de trabajo")
        root.addWidget(self.tabs, stretch=1)

        scroll = QScrollArea(self.tabs)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        board_host = QWidget(scroll)
        self._board = QHBoxLayout(board_host)
        self._board.setSpacing(Spacing.SM)
        self._columns: dict[MaintenanceWorkOrderStatus, _BoardColumn] = {}
        for status in _COLUMN_ORDER:
            column = _BoardColumn(status, self, board_host)
            self._columns[status] = column
            self._board.addWidget(column, stretch=1)
        scroll.setWidget(board_host)
        self.tabs.addTab(scroll, "Tablero")

        table_host = QWidget(self.tabs)
        table_layout = QVBoxLayout(table_host)
        table_actions = QHBoxLayout()
        self.table_buttons = {}
        for action, label, permission in ACTIONS:
            button = create_secondary_button(table_host, label.rstrip("…"),
                                             f"{label.rstrip('…')} la orden seleccionada")
            button.clicked.connect(lambda _c=False, a=action: self._run_selected(a))
            button.setVisible(presenter.can(permission))
            self.table_buttons[action] = button
            table_actions.addWidget(button)
        table_actions.addStretch(1)
        table_layout.addLayout(table_actions)
        self.table = StandardTable(
            [ColumnSpec("Folio"), ColumnSpec("Activo"), ColumnSpec("Tipo"),
             ColumnSpec("Estado"), ColumnSpec("Indicador"), ColumnSpec("Prioridad"),
             ColumnSpec("Vence", "date"), ColumnSpec("Asignada a")], table_host)
        self.table.setAccessibleName("Órdenes de trabajo")
        table_layout.addWidget(self.table, stretch=1)
        self.tabs.addTab(table_host, "Tabla")

        self.agenda = AgendaView(presenter, self.tabs)
        self.tabs.addTab(self.agenda, "Calendario")
        self.tabs.currentChanged.connect(self._tab_changed)

    # ── carga ────────────────────────────────────────────────────────────────
    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def reload(self) -> None:
        try:
            rows = self._presenter.maintenance_board()
        except Exception as exc:  # una página siempre muestra algo
            self._show_status(f"No fue posible cargar las órdenes de trabajo: {exc}",
                              error=True)
            return
        self._rows = {r.id: r for r in rows}
        by_status: dict[MaintenanceWorkOrderStatus, list] = {s: [] for s in _COLUMN_ORDER}
        for row in rows:
            by_status.setdefault(MaintenanceWorkOrderStatus(row.status), []).append(row)
        for status, column in self._columns.items():
            column.set_work_orders(by_status.get(status, []))
        self.table.load_rows(
            [[r.work_order_number, f"{r.asset_number} · {r.asset_name}",
              r.maintenance_type_label, r.status_label, r.indicator_label, r.priority_label,
              r.due_date or "", r.assigned_name] for r in rows],
            row_ids=[r.id for r in rows])
        self._empty.setVisible(not rows)
        self._loaded = True
        if self.tabs.currentWidget() is self.agenda:
            self.agenda.reload()

    def _tab_changed(self, _index: int) -> None:
        if self.tabs.currentWidget() is self.agenda:
            self.agenda.reload()

    def _show_status(self, text: str, *, error: bool = False) -> None:
        self._status.setText(text)
        self._status.setProperty("state", "ERROR" if error else "SUCCESS")
        self._status.show()

    def _apply(self, result) -> None:
        if result is None:          # el usuario canceló
            return
        if result.success:
            self._show_status(result.message)
            self.reload()
        else:
            MessageDialog.warning(self, "Órdenes de trabajo", result.message)

    # ── acciones ─────────────────────────────────────────────────────────────
    def run(self, action: str, work_order_id: str) -> None:
        self._apply(run_action(self, self._presenter, action, work_order_id))

    def move_to(self, work_order_id: str, target_status: str) -> None:
        """Soltar una tarjeta en otra columna = pedir al backend ese paso."""
        row = self._rows.get(work_order_id)
        if row is not None and row.status == target_status:
            return
        action = MOVE_ACTIONS.get(target_status)
        if action is None:
            MessageDialog.information(
                self, "Órdenes de trabajo",
                "Esa columna no es un paso que se pueda pedir moviendo la tarjeta.")
            return
        self.run(action, work_order_id)

    def _run_selected(self, action: str) -> None:
        work_order_id = self.table.selected_row_id()
        if not work_order_id:
            MessageDialog.information(self, "Órdenes de trabajo", "Selecciona una orden.")
            return
        self.run(action, work_order_id)

    def _new(self) -> None:
        self._apply(create_work_order(self, self._presenter))

    def _reading(self) -> None:
        self._apply(record_meter_reading(self, self._presenter))
