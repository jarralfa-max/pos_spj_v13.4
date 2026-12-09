"""MaintenanceAgendaPage (route ``assets.maintenance.calendar``; §96, SDLC-ASSET-018).

Agenda de órdenes de trabajo por día, semana o mes con los indicadores de §96
(vencido, hoy, próximo, bloqueado, esperando proveedor). El rango y el
indicador los calcula el backend (``AssetMaintenanceQueryService``) con la
fecha de hoy; la página sólo elige la vista y la fecha y pinta lo que recibe.
``AgendaView`` también es la vista «Calendario» del tablero de órdenes.
"""

from __future__ import annotations

from datetime import date, timedelta

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from frontend.desktop.components import (
    ColumnSpec,
    DateInput,
    PageHeader,
    StandardComboBox,
    StandardTable,
    ViewState,
    create_secondary_button,
    create_state_widget,
)
from frontend.desktop.components.icons import Icons
from frontend.desktop.themes.tokens import Spacing

_VIEWS = (("WEEK", "Semana"), ("DAY", "Día"), ("MONTH", "Mes"))
_STEP_DAYS = {"DAY": 1, "WEEK": 7}


class AgendaView(QWidget):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent)
        self._presenter = presenter
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Spacing.SM)

        bar = QHBoxLayout()
        self.view = StandardComboBox(self, accessible_name="Vista de la agenda")
        for value, label in _VIEWS:
            self.view.addItem(label, value)
        self.anchor = DateInput(self)
        self.anchor.setAccessibleName("Fecha de la agenda")
        previous = create_secondary_button(self, "Anterior", "Periodo anterior")
        previous.clicked.connect(lambda: self._shift(-1))
        following = create_secondary_button(self, "Siguiente", "Periodo siguiente")
        following.clicked.connect(lambda: self._shift(1))
        today = create_secondary_button(self, "Hoy", "Ir a hoy")
        today.clicked.connect(lambda: self.set_anchor(date.today()))
        for widget in (self.view, previous, self.anchor, following, today):
            bar.addWidget(widget)
        bar.addStretch(1)
        root.addLayout(bar)

        self.status = QLabel("", self)
        self.status.setProperty("state", "ERROR")
        self.status.setWordWrap(True)
        self.status.hide()
        root.addWidget(self.status)

        self.table = StandardTable(
            [ColumnSpec("Fecha", "date"), ColumnSpec("Folio"), ColumnSpec("Activo"),
             ColumnSpec("Tipo"), ColumnSpec("Estado"), ColumnSpec("Indicador"),
             ColumnSpec("Prioridad"), ColumnSpec("Asignada a")], self)
        self.table.setAccessibleName("Agenda de órdenes de trabajo")
        self.empty = create_state_widget(ViewState.EMPTY, self,
                                         message="No hay órdenes de trabajo en este periodo")
        root.addWidget(self.table, stretch=1)
        root.addWidget(self.empty)
        self.table.hide()
        # Se conectan al final: el cambio inicial de valores no dispara cargas.
        self.view.currentIndexChanged.connect(lambda _i: self.reload())
        self.anchor.dateChanged.connect(lambda _d: self.reload())

    def current_view(self) -> str:
        return self.view.currentData() or "WEEK"

    def set_anchor(self, value: date) -> None:
        self.anchor.setDate(QDate(value.year, value.month, value.day))

    def _shift(self, direction: int) -> None:
        current = self.anchor.date_value()
        view = self.current_view()
        if view == "MONTH":
            month_index = current.month - 1 + direction
            target = date(current.year + month_index // 12, month_index % 12 + 1, 1)
        else:
            target = current + timedelta(days=_STEP_DAYS[view] * direction)
        self.set_anchor(target)

    def reload(self) -> bool:
        try:
            rows = self._presenter.maintenance_agenda(self.current_view(),
                                                      self.anchor.date_value())
        except Exception as exc:  # una página siempre muestra algo
            self.status.setText(f"No fue posible cargar la agenda: {exc}")
            self.status.show()
            return False
        data = [[r.due_date or "", r.work_order_number, f"{r.asset_number} · {r.asset_name}",
                 r.maintenance_type_label, r.status_label, r.indicator_label, r.priority_label,
                 r.assigned_name] for r in rows]
        self.table.load_rows(data, row_ids=[r.id for r in rows])
        self.table.setVisible(bool(data))
        self.empty.setVisible(not data)
        self.status.hide()
        return True


class MaintenanceAgendaPage(QWidget):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("maintenanceAgendaPage")
        self._presenter = presenter
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Spacing.MD)
        root.addWidget(PageHeader(
            self, title="Agenda de mantenimiento",
            subtitle="Órdenes de trabajo por día, semana o mes: vencidas, de hoy, próximas, "
                     "bloqueadas o esperando proveedor.",
            icon=Icons.CALENDAR, compact=True))
        self.agenda = AgendaView(presenter, self)
        root.addWidget(self.agenda, stretch=1)
        self._table = self.agenda.table
        self._empty = self.agenda.empty
        self._status = self.agenda.status

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def reload(self) -> None:
        self._loaded = self.agenda.reload()
