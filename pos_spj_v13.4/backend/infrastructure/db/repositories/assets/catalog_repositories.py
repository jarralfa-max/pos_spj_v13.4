"""Repositorios de categorías y ubicaciones de Activos (SDLC-ASSET-010).

Implementan ``AssetCategoryRepositoryPort`` y ``AssetLocationRepositoryPort``.
"""

from __future__ import annotations

from backend.domain.assets.entities.asset_category import AssetCategory
from backend.domain.assets.entities.asset_location import AssetLocation
from backend.domain.assets.enums import (
    AssetCategoryStatus,
    AssetLocationStatus,
    AssetLocationType,
)
from backend.domain.assets.exceptions import (
    AssetAlreadyExistsError,
    AssetCategoryNotFoundError,
    AssetLocationNotFoundError,
)
from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase

_CATEGORY_COLS = "id, code, name, parent_category_id, status, notes, created_at, updated_at"
_LOCATION_COLS = ("id, branch_id, parent_location_id, code, name, location_type, status,"
                  " created_at, updated_at")


def _category(row: dict) -> AssetCategory:
    return AssetCategory(
        id=row["id"], name=row["name"], code=row["code"],
        parent_category_id=row["parent_category_id"],
        status=AssetCategoryStatus(row["status"]), notes=row["notes"],
        created_at=row["created_at"], updated_at=row["updated_at"])


def _location(row: dict) -> AssetLocation:
    return AssetLocation(
        id=row["id"], branch_id=row["branch_id"], code=row["code"], name=row["name"],
        location_type=AssetLocationType(row["location_type"]),
        parent_location_id=row["parent_location_id"],
        status=AssetLocationStatus(row["status"]),
        created_at=row["created_at"], updated_at=row["updated_at"])


class SqliteAssetCategoryRepository(AssetsRepositoryBase):
    def save(self, category: AssetCategory) -> None:
        self._insert(
            f"INSERT INTO asset_categories ({_CATEGORY_COLS}) VALUES (?,?,?,?,?,?,?,?)",
            (category.id, category.code, category.name, category.parent_category_id,
             category.status.value, category.notes, category.created_at, category.updated_at),
            AssetAlreadyExistsError, "Categoría")

    def update(self, category: AssetCategory) -> None:
        cursor = self._execute(
            "UPDATE asset_categories SET name=?, parent_category_id=?, status=?, notes=?,"
            " updated_at=? WHERE id=?",
            (category.name, category.parent_category_id, category.status.value,
             category.notes, category.updated_at, category.id))
        if cursor.rowcount == 0:
            raise AssetCategoryNotFoundError(f"No existe la categoría {category.id}")

    def get(self, category_id: str) -> AssetCategory | None:
        row = self._query_one(f"SELECT {_CATEGORY_COLS} FROM asset_categories WHERE id=?",
                              (category_id,))
        return _category(row) if row else None

    def get_by_code(self, code: str) -> AssetCategory | None:
        row = self._query_one(f"SELECT {_CATEGORY_COLS} FROM asset_categories WHERE code=?",
                              ((code or "").strip().upper(),))
        return _category(row) if row else None

    def list_active(self) -> list[AssetCategory]:
        return [_category(r) for r in self._query(
            f"SELECT {_CATEGORY_COLS} FROM asset_categories WHERE status=? ORDER BY name",
            (AssetCategoryStatus.ACTIVE.value,))]

    def list_all(self) -> list[AssetCategory]:
        return [_category(r) for r in self._query(
            f"SELECT {_CATEGORY_COLS} FROM asset_categories ORDER BY name")]


class SqliteAssetLocationRepository(AssetsRepositoryBase):
    def save(self, location: AssetLocation) -> None:
        self._insert(
            f"INSERT INTO asset_locations ({_LOCATION_COLS}) VALUES (?,?,?,?,?,?,?,?,?)",
            (location.id, location.branch_id, location.parent_location_id, location.code,
             location.name, location.location_type.value, location.status.value,
             location.created_at, location.updated_at),
            AssetAlreadyExistsError, "Ubicación")

    def update(self, location: AssetLocation) -> None:
        cursor = self._execute(
            "UPDATE asset_locations SET name=?, parent_location_id=?, status=?, updated_at=?"
            " WHERE id=?",
            (location.name, location.parent_location_id, location.status.value,
             location.updated_at, location.id))
        if cursor.rowcount == 0:
            raise AssetLocationNotFoundError(f"No existe la ubicación {location.id}")

    def get(self, location_id: str) -> AssetLocation | None:
        row = self._query_one(f"SELECT {_LOCATION_COLS} FROM asset_locations WHERE id=?",
                              (location_id,))
        return _location(row) if row else None

    def list_by_branch(self, branch_id: str) -> list[AssetLocation]:
        return [_location(r) for r in self._query(
            f"SELECT {_LOCATION_COLS} FROM asset_locations WHERE branch_id=? ORDER BY code",
            (branch_id,))]

    def list_children(self, parent_location_id: str) -> list[AssetLocation]:
        return [_location(r) for r in self._query(
            f"SELECT {_LOCATION_COLS} FROM asset_locations WHERE parent_location_id=?"
            " ORDER BY code", (parent_location_id,))]
