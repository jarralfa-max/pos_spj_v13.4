"""AssetDetailPage (ASSET-18, route ``assets.detail``) — read-only summary
of one activo.

§94 describes a full tabbed ``AssetSummaryHeader`` (Resumen/Información/
Ubicación/Custodia/Mantenimiento/Inspecciones/Costos/Documentos/Garantía/
Movimientos/Finanzas/Auditoría), each tab with its own ``route_id``.
SDLC-ASSET-012 builds the tabs whose data already exists (registro de
SDLC-ASSET-010): Resumen, Información, Ubicación y Custodia. The rest arrive
with the items that persist their data — an empty tab with nothing real to
show would be worse than no tab.
"""

from __future__ import annotations

from PyQt5.QtWidgets import QFormLayout, QLabel, QVBoxLayout, QWidget

from frontend.desktop.components import PageHeader, SectionCard, ViewState, create_state_widget
from frontend.desktop.components.icons import Icons
from frontend.desktop.components.tabs import Tabs
from frontend.desktop.themes.tokens import Spacing

#: (route_id, título, campos (clave, etiqueta)) de cada pestaña de §94 con dato.
_TABS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("assets.detail.summary", "Resumen", (
        ("asset_number", "Folio"), ("category_name", "Categoría"), ("status", "Estado"),
        ("condition", "Condición"), ("criticality", "Criticidad"),
    )),
    ("assets.detail.information", "Información", (
        ("manufacturer", "Fabricante"), ("model", "Modelo"),
        ("serial_number", "Número de serie"), ("tag_number", "Etiqueta"),
        ("warranty_status", "Garantía"), ("description", "Descripción"),
    )),
    ("assets.detail.location", "Ubicación", (
        ("branch_name", "Sucursal"), ("location_name", "Ubicación"),
    )),
    ("assets.detail.custody", "Custodia", (
        ("custodian_name", "Custodio"), ("custody", "Custodia"),
    )),
)


class AssetDetailPage(QWidget):
    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("assetDetailPage")
        self._presenter = presenter
        self._asset_id: str | None = None

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(Spacing.MD)

        self._header = PageHeader(
            self, title="Detalle de activo", subtitle="", icon=Icons.ASSETS, compact=True)
        self._root.addWidget(self._header)

        self._card = SectionCard(self, title="Información del activo")
        self._tabs = Tabs(self._card)
        self._tabs.setAccessibleName("Secciones del activo")
        self._tab_route_ids: list[str] = []
        self._labels: dict[str, QLabel] = {}
        for route_id, title, fields in _TABS:
            tab = QWidget(self._tabs)
            tab.setObjectName(route_id)
            tab.setProperty("route_id", route_id)
            form = QFormLayout(tab)
            form.setSpacing(Spacing.SM)
            for key, caption in fields:
                value_label = QLabel("—", tab)
                value_label.setWordWrap(True)
                self._labels[key] = value_label
                form.addRow(QLabel(f"{caption}:", tab), value_label)
            self._tabs.addTab(tab, title)
            self._tab_route_ids.append(route_id)
        self._card.body().addWidget(self._tabs)

        self._empty = create_state_widget(
            ViewState.EMPTY, self, message="Selecciona un activo del directorio")
        self._root.addWidget(self._empty)
        self._root.addWidget(self._card, stretch=1)
        self._card.hide()

    def tab_route_ids(self) -> tuple[str, ...]:
        return tuple(self._tab_route_ids)

    def current_tab_route_id(self) -> str | None:
        index = self._tabs.currentIndex()
        return self._tab_route_ids[index] if 0 <= index < len(self._tab_route_ids) else None

    def select_tab(self, route_id: str) -> bool:
        if route_id not in self._tab_route_ids:
            return False
        self._tabs.setCurrentIndex(self._tab_route_ids.index(route_id))
        return True

    def show_asset(self, asset_id: str) -> None:
        self._asset_id = asset_id
        self.reload()

    def ensure_loaded(self) -> None:
        pass  # nothing to preload without a selected asset (§94 route enters via a row click)

    def reload(self) -> None:
        if not self._asset_id:
            self._card.hide()
            self._empty.show()
            return
        try:
            detail = self._presenter.detail(self._asset_id)
        except Exception:
            detail = None
        if detail is None:
            self._card.hide()
            self._empty.show()
            return
        self._empty.hide()
        self._card.show()
        asset = detail.asset
        self._header.set_subtitle(asset.name)
        warranty = getattr(asset, "warranty_status", None)
        values = {
            "asset_number": asset.asset_number,
            "category_name": asset.category_name,
            "status": asset.status.value,
            "condition": asset.condition.value,
            "criticality": asset.criticality.value,
            "manufacturer": detail.manufacturer,
            "model": detail.model,
            "serial_number": detail.serial_number,
            "tag_number": getattr(asset, "tag_number", None),
            "warranty_status": warranty.value if warranty is not None else None,
            "description": detail.description,
            "branch_name": getattr(asset, "branch_name", None),
            "location_name": asset.location_name,
            "custodian_name": getattr(asset, "custodian_name", None),
            "custody": ("Con custodio activo" if detail.has_active_assignment
                        else "Sin custodio activo"),
        }
        for key, value in values.items():
            self._labels[key].setText(value or "—")
