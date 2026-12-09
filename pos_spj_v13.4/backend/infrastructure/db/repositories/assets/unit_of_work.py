"""AssetsUnitOfWork — una frontera transaccional para el registro de Activos.

Activo, categoría, ubicación, etiqueta y folio se escriben juntos o no se
escriben. Los repositorios nunca confirman; la UoW más externa de la conexión
es la dueña de la transacción (``TransactionalUnitOfWork``).
"""

from __future__ import annotations

from typing import Any

from backend.infrastructure.db.repositories.assets.asset_number import (
    AssetNumberGenerator,
    SqliteAssetNumberSettingsRepository,
)
from backend.infrastructure.db.repositories.assets.asset_repository import SqliteAssetRepository
from backend.infrastructure.db.repositories.assets.catalog_repositories import (
    SqliteAssetCategoryRepository,
    SqliteAssetLocationRepository,
)
from backend.infrastructure.db.repositories.assets.custody_repositories import (
    SqliteAssetAssignmentRepository,
    SqliteAssetLoanRepository,
)
from backend.infrastructure.db.repositories.assets.maintenance_repositories import (
    SqliteMaintenanceExecutionRepository,
    SqliteMaintenancePlanRepository,
    SqliteMaintenanceResourceRepository,
    SqliteMaintenanceTaskRepository,
    SqliteMaintenanceWorkOrderRepository,
    WorkOrderNumberGenerator,
)
from backend.infrastructure.db.repositories.assets.meter_repositories import (
    SqliteAssetMeterReadingRepository,
    SqliteAssetMeterRepository,
)
from backend.infrastructure.db.repositories.assets.operations_repositories import (
    SqliteAssetAuditLog,
    SqliteAssetOutboxRepository,
    SqliteAssetProcessedEvents,
    SqliteAssetProcessedOperations,
)
from backend.infrastructure.db.repositories.assets.tag_repository import SqliteAssetTagRepository
from backend.infrastructure.db.repositories.assets.transfer_repository import (
    SqliteAssetTransferRepository,
)
from backend.infrastructure.db.transaction import TransactionalUnitOfWork


class AssetsUnitOfWork(TransactionalUnitOfWork):
    def __init__(self, connection: Any) -> None:
        self.connection = connection
        self.assets = SqliteAssetRepository(connection)
        self.categories = SqliteAssetCategoryRepository(connection)
        self.locations = SqliteAssetLocationRepository(connection)
        self.tags = SqliteAssetTagRepository(connection)
        self.number_settings = SqliteAssetNumberSettingsRepository(connection)
        self.asset_numbers = AssetNumberGenerator(connection, self.number_settings)
        # SDLC-ASSET-011: auditoría, outbox e idempotencia en la misma transacción.
        self.audit = SqliteAssetAuditLog(connection)
        self.outbox = SqliteAssetOutboxRepository(connection)
        self.operations = SqliteAssetProcessedOperations(connection)
        self.processed_events = SqliteAssetProcessedEvents(connection)
        # SDLC-ASSET-014: custodia y préstamos.
        self.assignments = SqliteAssetAssignmentRepository(connection)
        self.loans = SqliteAssetLoanRepository(connection)
        # SDLC-ASSET-015: transferencias entre sucursales.
        self.transfers = SqliteAssetTransferRepository(connection)
        # SDLC-ASSET-016: planes, órdenes de trabajo y su ejecución.
        self.maintenance_plans = SqliteMaintenancePlanRepository(connection)
        self.work_orders = SqliteMaintenanceWorkOrderRepository(connection)
        self.work_order_numbers = WorkOrderNumberGenerator(connection)
        self.work_order_tasks = SqliteMaintenanceTaskRepository(connection)
        self.work_order_executions = SqliteMaintenanceExecutionRepository(connection)
        self.work_order_resources = SqliteMaintenanceResourceRepository(connection)
        # SDLC-ASSET-017: medidores y lecturas.
        self.meters = SqliteAssetMeterRepository(connection)
        self.meter_readings = SqliteAssetMeterReadingRepository(connection)
        self._completed = False
