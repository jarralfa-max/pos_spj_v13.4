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
from backend.infrastructure.db.repositories.assets.tag_repository import SqliteAssetTagRepository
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
        self._completed = False
