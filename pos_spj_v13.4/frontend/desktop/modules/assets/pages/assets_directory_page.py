"""AssetsDirectoryPage (ASSET-18, route ``assets.directory``) — listado y
búsqueda de activos de la sucursal activa.

Mirrors ``frontend/desktop/modules/customers_crm/pages/_directory_base.py``'s
search+status+StandardTable shape, built directly here (not as a shared base
class) since Activos has one directory page today, unlike CRM's four
simultaneous ones — extracting a base class before a second consumer exists
would be premature.

SDLC-ASSET-012: filtros y columnas de §93 que tienen dato (búsqueda por folio,
nombre, serie o etiqueta; sucursal, categoría, ubicación, custodio, estado,
condición, criticidad y garantía). «Valor proyectado» y «Acciones» esperan a
Finanzas (SDLC-ASSET-024) y a los casos de uso (SDLC-ASSET-011).
"""

from __future__ import annotations

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from backend.domain.assets.enums import (
    AssetCondition,
    AssetCriticality,
    AssetStatus,
    AssetWarrantyStatus,
)
from frontend.desktop.components import (
    ColumnSpec,
    PageHeader,
    SearchableComboBox,
    SearchInput,
    SectionCard,
    StandardTable,
    ViewState,
    create_state_widget,
)
from frontend.desktop.components.icons import Icons
from frontend.desktop.modules.assets.assets_presenter import ALL_BRANCHES
from frontend.desktop.themes.tokens import Spacing

_STATUS_LABELS = {
    AssetStatus.DRAFT.value: "Borrador", AssetStatus.AVAILABLE.value: "Disponible",
    AssetStatus.ASSIGNED.value: "Asignado", AssetStatus.IN_USE.value: "En uso",
    AssetStatus.IN_MAINTENANCE.value: "En mantenimiento",
    AssetStatus.OUT_OF_SERVICE.value: "Fuera de servicio", AssetStatus.LOANED.value: "Prestado",
    AssetStatus.MISSING.value: "No localizado",
    AssetStatus.DISPOSAL_PENDING.value: "Baja pendiente", AssetStatus.DISPOSED.value: "Dado de baja",
    AssetStatus.SOLD.value: "Vendido", AssetStatus.DONATED.value: "Donado",
    AssetStatus.STOLEN.value: "Robado", AssetStatus.LOST.value: "Perdido",
}
_CONDITION_LABELS = {
    AssetCondition.NEW.value: "Nuevo", AssetCondition.GOOD.value: "Bueno",
    AssetCondition.FAIR.value: "Regular", AssetCondition.POOR.value: "Malo",
    AssetCondition.DAMAGED.value: "Dañado", AssetCondition.UNUSABLE.value: "Inservible",
}
_CRITICALITY_LABELS = {
    AssetCriticality.LOW.value: "Baja", AssetCriticality.MEDIUM.value: "Media",
    AssetCriticality.HIGH.value: "Alta", AssetCriticality.CRITICAL.value: "Crítica",
}
_WARRANTY_LABELS = {
    AssetWarrantyStatus.NONE.value: "Sin garantía", AssetWarrantyStatus.ACTIVE.value: "Vigente",
    AssetWarrantyStatus.EXPIRING.value: "Por vencer",
    AssetWarrantyStatus.EXPIRED.value: "Vencida", AssetWarrantyStatus.VOID.value: "Anulada",
}
_COLUMNS = ("Folio", "Etiqueta", "Activo", "Categoría", "Serie", "Sucursal", "Ubicación",
            "Custodio", "Condición", "Estado")


class AssetsDirectoryPage(QWidget):
    entity_selected = pyqtSignal(str)

    def __init__(self, presenter, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("assetsDirectoryPage")
        self._presenter = presenter
        self._loaded = False
        self._reloading = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(Spacing.MD)
        root.addWidget(PageHeader(
            self, title="Directorio", subtitle="Listado y búsqueda de activos.",
            icon=Icons.ASSETS, compact=True))

        self._status = QLabel("", self)
        self._status.setObjectName("assetsDirectoryStatus")
        self._status.setProperty("state", "ERROR")
        self._status.setWordWrap(True)
        self._status.hide()
        root.addWidget(self._status)

        card = SectionCard(self, title="Directorio de activos")
        filter_row = QHBoxLayout()
        filter_row.setSpacing(Spacing.SM)
        self._search = SearchInput(
            self, placeholder="Buscar por folio, nombre, serie o etiqueta…")
        self._search.setAccessibleName("Buscar activos")
        self._search.search_changed.connect(lambda *_: self.reload())
        filter_row.addWidget(self._search, stretch=1)
        card.body().addLayout(filter_row)

        catalog_row = QHBoxLayout()
        catalog_row.setSpacing(Spacing.SM)
        self._branch_filter = self._combo(catalog_row, "Sucursal actual", "Filtrar por sucursal")
        self._category_filter = self._combo(catalog_row, "Todas las categorías",
                                            "Filtrar por categoría")
        self._location_filter = self._combo(catalog_row, "Todas las ubicaciones",
                                            "Filtrar por ubicación")
        self._custodian_filter = self._combo(catalog_row, "Todos los custodios",
                                             "Filtrar por custodio")
        card.body().addLayout(catalog_row)

        state_row = QHBoxLayout()
        state_row.setSpacing(Spacing.SM)
        self._status_filter = self._combo(state_row, "Todos los estados", "Filtrar por estado",
                                          [("", "Todos"), *_STATUS_LABELS.items()])
        self._condition_filter = self._combo(state_row, "Todas las condiciones",
                                             "Filtrar por condición",
                                             [("", "Todas"), *_CONDITION_LABELS.items()])
        self._criticality_filter = self._combo(state_row, "Todas las criticidades",
                                               "Filtrar por criticidad",
                                               [("", "Todas"), *_CRITICALITY_LABELS.items()])
        self._warranty_filter = self._combo(state_row, "Cualquier garantía",
                                            "Filtrar por garantía",
                                            [("", "Cualquiera"), *_WARRANTY_LABELS.items()])
        card.body().addLayout(state_row)

        self._stack = QStackedWidget(self)
        self._table = StandardTable(
            [ColumnSpec(title, "status") if title == "Estado" else ColumnSpec(title)
             for title in _COLUMNS], self)
        self._table.setAccessibleName("Listado de activos")
        self._table.doubleClicked.connect(self._on_row_activated)
        self._empty = create_state_widget(
            ViewState.EMPTY, self, message="No se encontraron activos")
        self._stack.addWidget(self._table)
        self._stack.addWidget(self._empty)
        card.body().addWidget(self._stack)
        root.addWidget(card, stretch=1)

    def _combo(self, row: QHBoxLayout, placeholder: str, accessible: str,
               options: list[tuple] | None = None) -> SearchableComboBox:
        combo = SearchableComboBox(self, placeholder=placeholder)
        combo.setAccessibleName(accessible)
        if options:
            combo.set_options(options)
        combo.selection_changed.connect(lambda *_: self.reload())
        row.addWidget(combo)
        return combo

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def _refresh_catalog_options(self) -> None:
        options = getattr(self._presenter, "directory_options", None)
        if not callable(options):
            return
        catalogs = options()
        self._branch_filter.set_options(
            [(ALL_BRANCHES, "Todas las sucursales"), *catalogs.get("branches", [])],
            keep_selection=True)
        self._category_filter.set_options(catalogs.get("categories", []), keep_selection=True)
        self._location_filter.set_options(catalogs.get("locations", []), keep_selection=True)
        self._custodian_filter.set_options(catalogs.get("custodians", []), keep_selection=True)

    def reload(self) -> None:
        if self._reloading:
            return
        self._reloading = True
        try:
            self._refresh_catalog_options()
            assets = self._presenter.directory(
                branch_id=self._branch_filter.current_id() or None,
                search=self._search.text().strip(),
                status=self._status_filter.current_id() or None,
                condition=self._condition_filter.current_id() or None,
                criticality=self._criticality_filter.current_id() or None,
                category_id=self._category_filter.current_id() or None,
                location_id=self._location_filter.current_id() or None,
                custodian_user_id=self._custodian_filter.current_id() or None,
                warranty_status=self._warranty_filter.current_id() or None)
            rows = [self._row(asset) for asset in assets]
            row_ids = [asset.id for asset in assets]
            self._table.load_rows(rows, row_ids=row_ids)
            self._stack.setCurrentWidget(self._table if rows else self._empty)
            self._loaded = True
            self._status.hide()
        except Exception as exc:  # a page must always show *something*
            self._status.setText(f"No fue posible cargar el directorio: {exc}")
            self._status.show()
        finally:
            self._reloading = False

    def _on_row_activated(self, _index) -> None:
        row_id = self._table.selected_row_id()
        if row_id:
            self.entity_selected.emit(row_id)

    @staticmethod
    def _row(asset) -> list[str]:
        condition = asset.condition.value
        return [
            asset.asset_number, getattr(asset, "tag_number", None) or "—", asset.name,
            asset.category_name or "—", getattr(asset, "serial_number", None) or "—",
            getattr(asset, "branch_name", None) or "—", asset.location_name or "—",
            getattr(asset, "custodian_name", None) or "—",
            _CONDITION_LABELS.get(condition, condition),
            _STATUS_LABELS.get(asset.status.value, asset.status.value),
        ]
