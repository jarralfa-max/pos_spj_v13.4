"""Composición de los servicios de consulta de Activos (SDLC-ASSET-012).

La UI no puede tocar repositorios (guardia de ASSET-1), así que el shell pide
aquí el diccionario que inyecta en ``AssetsPresenter``, igual que el resolvedor
de alcance (``AssetScopeResolver.from_connection``). Los repositorios son los de
SDLC-ASSET-010. Custodia (014), transferencias (015) y mantenimiento (016) ya
están; garantías y bajas se agregan cuando sus ítems construyan su persistencia
(ASSET-022/026).
"""

from __future__ import annotations

from backend.application.assets.queries.asset_read_services import (
    AssetDashboardQueryService,
    AssetDetailQueryService,
    AssetDirectoryQueryService,
    MaintenanceWorkOrderQueryService,
)


def build_asset_query_services(connection) -> dict[str, object]:
    from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
    from backend.application.assets.integrations.procurement_supplier_lookup import (
        ProcurementSupplierLookup,
    )
    from backend.application.assets.queries.custody_query_service import (
        AssetCustodyQueryService,
    )
    from backend.application.assets.queries.maintenance_query_service import (
        AssetMaintenanceQueryService,
    )
    from backend.application.assets.queries.transfer_query_service import (
        AssetTransferQueryService,
    )
    from backend.infrastructure.db.repositories.assets import (
        SqliteAssetAssignmentRepository,
        SqliteAssetCategoryRepository,
        SqliteAssetLoanRepository,
        SqliteAssetLocationRepository,
        SqliteAssetMeterRepository,
        SqliteAssetRepository,
        SqliteAssetTagRepository,
        SqliteAssetTransferRepository,
        SqliteMaintenanceTaskRepository,
        SqliteMaintenanceWorkOrderRepository,
    )
    from backend.infrastructure.db.repositories.assets.display_names import (
        SqliteAssetDisplayNames,
    )

    assets = SqliteAssetRepository(connection)
    categories = SqliteAssetCategoryRepository(connection)
    locations = SqliteAssetLocationRepository(connection)
    tags = SqliteAssetTagRepository(connection)
    names = SqliteAssetDisplayNames(connection)
    assignments = SqliteAssetAssignmentRepository(connection)
    work_orders = SqliteMaintenanceWorkOrderRepository(connection)
    employees = HrEmployeeLookup(connection)
    return {
        "dashboard": AssetDashboardQueryService(assets),
        "directory": AssetDirectoryQueryService(assets, categories, locations,
                                                tags=tags, names=names),
        # SDLC-ASSET-014: el detalle ya lee la custodia real.
        "detail": AssetDetailQueryService(assets, categories, locations, assignments,
                                          tags=tags, names=names),
        "custody": AssetCustodyQueryService(
            assets, assignments, SqliteAssetLoanRepository(connection), names=names,
            employees=employees),
        # SDLC-ASSET-015
        "transfers": AssetTransferQueryService(
            assets, SqliteAssetTransferRepository(connection), names=names),
        # SDLC-ASSET-016: el tablero y la agenda leen órdenes reales.
        "work_orders": MaintenanceWorkOrderQueryService(work_orders, assets=assets),
        # SDLC-ASSET-018: tablero, agenda con indicadores y opciones de los formularios.
        "maintenance": AssetMaintenanceQueryService(
            assets, work_orders, tasks=SqliteMaintenanceTaskRepository(connection),
            meters=SqliteAssetMeterRepository(connection), names=names,
            employees=employees, suppliers=ProcurementSupplierLookup(connection)),
    }
