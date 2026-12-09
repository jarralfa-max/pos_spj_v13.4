"""Persistencia SQLite del EAM de Activos (SDLC-ASSET-010)."""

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
from backend.infrastructure.db.repositories.assets.unit_of_work import AssetsUnitOfWork

__all__ = [
    "AssetNumberGenerator",
    "AssetsUnitOfWork",
    "SqliteAssetAssignmentRepository",
    "SqliteAssetAuditLog",
    "SqliteAssetCategoryRepository",
    "SqliteAssetOutboxRepository",
    "SqliteAssetProcessedEvents",
    "SqliteAssetProcessedOperations",
    "SqliteAssetLoanRepository",
    "SqliteAssetLocationRepository",
    "SqliteAssetMeterReadingRepository",
    "SqliteAssetMeterRepository",
    "SqliteAssetNumberSettingsRepository",
    "SqliteAssetRepository",
    "SqliteAssetTagRepository",
    "SqliteAssetTransferRepository",
    "SqliteMaintenanceExecutionRepository",
    "SqliteMaintenancePlanRepository",
    "SqliteMaintenanceResourceRepository",
    "SqliteMaintenanceTaskRepository",
    "SqliteMaintenanceWorkOrderRepository",
    "WorkOrderNumberGenerator",
]
