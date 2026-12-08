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
from backend.infrastructure.db.repositories.assets.operations_repositories import (
    SqliteAssetAuditLog,
    SqliteAssetOutboxRepository,
    SqliteAssetProcessedEvents,
    SqliteAssetProcessedOperations,
)
from backend.infrastructure.db.repositories.assets.tag_repository import SqliteAssetTagRepository
from backend.infrastructure.db.repositories.assets.unit_of_work import AssetsUnitOfWork

__all__ = [
    "AssetNumberGenerator",
    "AssetsUnitOfWork",
    "SqliteAssetAuditLog",
    "SqliteAssetCategoryRepository",
    "SqliteAssetOutboxRepository",
    "SqliteAssetProcessedEvents",
    "SqliteAssetProcessedOperations",
    "SqliteAssetLocationRepository",
    "SqliteAssetNumberSettingsRepository",
    "SqliteAssetRepository",
    "SqliteAssetTagRepository",
]
