"""Página «Pendientes» de Mermas (SDLC-LOSS-001): revisar, aprobar o rechazar.

Sólo presentación: todo pasa por ``LossApprovalPresenter``. Aprobar descarga el
inventario y pide el asiento; quien reportó no puede aprobar, y por encima del
umbral se exige el permiso de gerente (lo valida el servicio, no la pantalla).
"""
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QLineEdit

from frontend.desktop.components import (
    ColumnSpec,
    StandardPage,
    StandardTable,
    create_secondary_button,
)
from frontend.desktop.components.buttons import create_primary_button
from frontend.desktop.components.dialogs import MessageDialog

_COLUMNAS = [
    ColumnSpec(title="Fecha", min_width=120),
    ColumnSpec(title="Estado", min_width=90),
    ColumnSpec(title="Clasificación", min_width=120),
    ColumnSpec(title="Causa", min_width=120),
    ColumnSpec(title="Productos", min_width=200, preferred_width=280, stretch=True),
    ColumnSpec(title="Notas", min_width=160),
]


class LossApprovalPage(StandardPage):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent, title="Pendientes",
                         subtitle="Mermas enviadas que esperan revisión y aprobación.")
        self._presenter = presenter
        self._loaded = False
        self.setObjectName("lossesApprovalPage")
        root = self.content_layout
        self.table = StandardTable(_COLUMNAS, self)
        root.addWidget(self.table, stretch=1)
        motivo = QHBoxLayout()
        motivo.addWidget(QLabel("Motivo / comentario", self))
        self.reason = QLineEdit(self)
        self.reason.setPlaceholderText("Obligatorio para rechazar")
        motivo.addWidget(self.reason, stretch=1)
        root.addLayout(motivo)
        acciones = QHBoxLayout()
        actualizar = create_secondary_button(text="Actualizar")
        actualizar.clicked.connect(self.refresh)
        acciones.addWidget(actualizar)
        acciones.addStretch(1)
        self.reject_button = create_secondary_button(text="Rechazar")
        self.reject_button.clicked.connect(self._reject)
        acciones.addWidget(self.reject_button)
        self.approve_button = create_primary_button(self, "Aprobar")
        self.approve_button.clicked.connect(self._approve)
        acciones.addWidget(self.approve_button)
        root.addLayout(acciones)
        self.status = QLabel("", self)
        root.addWidget(self.status)

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.refresh()
            self._loaded = True

    def refresh(self) -> None:
        try:
            filas, ids = self._presenter.rows(self._presenter.pending())
        except Exception as exc:  # noqa: BLE001 — frontera de UI
            MessageDialog.warning(self, "Pendientes", str(exc))
            return
        self.table.load_rows(filas, row_ids=ids)

    def _selected(self):
        case_id = self.table.selected_row_id()
        if not case_id:
            MessageDialog.warning(self, "Pendientes", "Selecciona un expediente.")
        return case_id

    def _approve(self) -> None:
        self._decide(self._presenter.approve, "aprobado")

    def _reject(self) -> None:
        self._decide(self._presenter.reject, "rechazado")

    def _decide(self, action, label: str) -> None:
        case_id = self._selected()
        if not case_id:
            return
        try:
            result = action(case_id, self.reason.text())
        except Exception as exc:  # noqa: BLE001 — frontera de UI
            MessageDialog.warning(self, "No fue posible decidir", str(exc))
            return
        self.status.setText(f"Expediente {label} · {result.status}")
        self.reason.clear()
        self.refresh()
