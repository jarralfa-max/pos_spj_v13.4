"""Adaptador ``SupplierLookupPort`` sobre Compras (§28, SDLC-ASSET-016).

Compras es dueño del maestro de proveedores; Activos sólo lee una referencia
delgada a través de las consultas canónicas del maestro
(``SupplierDirectorySearchQueryService`` — la misma definición de «comprable»
que usa la puerta de Compras). Un servicio externo se paga como CxP en Compras
(decisión 2026-11-02, SDLC-ASSET-019), así que sólo un proveedor comprable
cuenta como activo para asignarle una orden. Nunca duplica proveedores.
"""

from __future__ import annotations

from backend.domain.assets.exceptions import SupplierLookupUnavailableError
from backend.domain.assets.integration_ports import SupplierRef


class ProcurementSupplierLookup:
    def __init__(self, connection, *, directory=None, detail=None) -> None:
        if directory is None:
            from backend.application.suppliers.queries.supplier_search_query_service import (
                SearchProcurementSuppliersQueryService,
            )
            directory = SearchProcurementSuppliersQueryService(connection)
        if detail is None:
            from backend.application.suppliers.queries.supplier_read_services import (
                SupplierDetailQueryService,
            )
            detail = SupplierDetailQueryService(connection)
        self._directory = directory
        self._detail = detail

    def find_by_id(self, supplier_id: str) -> SupplierRef | None:
        if not supplier_id:
            return None
        try:
            header = self._detail.get_header(supplier_id)
            if header is None:
                return None
            active = self._directory.is_purchasable(supplier_id)
        except Exception as exc:  # sin el maestro de Compras no se puede afirmar nada
            raise SupplierLookupUnavailableError(f"Compras no disponible: {exc}") from exc
        name = header.get("trade_name") or header.get("legal_name") or str(supplier_id)
        code = header.get("supplier_code") or ""
        return SupplierRef(id=str(header["id"]), name=f"{code} · {name}" if code else name,
                           active=bool(active))

    def search(self, query: str, *, limit: int = 20) -> list[SupplierRef]:
        from backend.application.suppliers.queries.supplier_search_query_service import (
            SupplierSearchQuery,
        )

        try:
            found = self._directory.search(SupplierSearchQuery(
                text=(query or "").strip() or None, active_only=True,
                page_size=max(int(limit), 1)))
        except Exception as exc:
            raise SupplierLookupUnavailableError(f"Compras no disponible: {exc}") from exc
        return [SupplierRef(id=s.supplier_id, name=s.label,
                            active=s.status == "ACTIVE" and not s.purchasing_blocked)
                for s in found]
