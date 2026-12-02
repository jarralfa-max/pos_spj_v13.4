"""Composición de los servicios de consulta de Activos (SDLC-ASSET-012).

La UI no puede tocar repositorios (guardia de ASSET-1), así que el shell pide
aquí el diccionario que inyecta en ``AssetsPresenter``, igual que el resolvedor
de alcance (``AssetScopeResolver.from_connection``). Los repositorios son los de
SDLC-ASSET-010. Mantenimiento, custodia, garantías y bajas se agregan cuando
sus ítems construyan su persistencia (ASSET-014/016/022/026).
"""

from __future__ import annotations

from backend.application.assets.queries.asset_read_services import (
    AssetDashboardQueryService,
    AssetDetailQueryService,
    AssetDirectoryQueryService,
)


def build_asset_query_services(connection) -> dict[str, object]:
    from backend.infrastructure.db.repositories.assets import (
        SqliteAssetCategoryRepository,
        SqliteAssetLocationRepository,
        SqliteAssetRepository,
        SqliteAssetTagRepository,
    )
    from backend.infrastructure.db.repositories.assets.display_names import (
        SqliteAssetDisplayNames,
    )

    assets = SqliteAssetRepository(connection)
    categories = SqliteAssetCategoryRepository(connection)
    locations = SqliteAssetLocationRepository(connection)
    tags = SqliteAssetTagRepository(connection)
    names = SqliteAssetDisplayNames(connection)
    return {
        "dashboard": AssetDashboardQueryService(assets),
        "directory": AssetDirectoryQueryService(assets, categories, locations,
                                                tags=tags, names=names),
        "detail": AssetDetailQueryService(assets, categories, locations, None,
                                          tags=tags, names=names),
    }
