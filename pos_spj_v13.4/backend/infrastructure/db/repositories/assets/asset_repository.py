"""SqliteAssetRepository — implementa ``AssetRepositoryPort`` (SDLC-ASSET-010).

Concurrencia optimista: el repositorio recuerda la ``version`` con la que leyó
o guardó cada activo y ``update`` sólo escribe si la fila sigue en esa versión
(``AssetConcurrencyError`` si otro la cambió antes). Un activo que este
repositorio no leyó se acepta sólo si su versión es mayor que la guardada.
"""

from __future__ import annotations

from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.enums import (
    AssetCondition,
    AssetCriticality,
    AssetOwnershipType,
    AssetStatus,
    AssetWarrantyStatus,
)
from backend.domain.assets.exceptions import (
    AssetAlreadyExistsError,
    AssetConcurrencyError,
    AssetNotFoundError,
)
from backend.infrastructure.db.repositories.assets.base import (
    AssetsRepositoryBase,
    from_iso,
    to_iso,
)

_COLUMNS = (
    "id", "asset_number", "operation_id", "name", "asset_category_id", "description",
    "manufacturer", "model", "serial_number", "acquisition_date", "commissioned_at",
    "origin_branch_id", "current_branch_id", "current_location_id", "custodian_user_id",
    "responsible_employee_id", "supplier_id", "purchase_reference_id", "financial_asset_id",
    "status", "condition", "criticality", "ownership_type", "warranty_status",
    "expected_useful_life_months", "operational_start_date", "notes", "created_by_user_id",
    "version", "created_at", "updated_at",
)
_COLS = ", ".join(_COLUMNS)
# Lo que puede cambiar tras el alta (id, folio, operación y creación son inmutables).
_MUTABLE = tuple(c for c in _COLUMNS
                 if c not in ("id", "asset_number", "operation_id", "created_by_user_id",
                              "created_at"))


def _row(asset: Asset) -> dict:
    return {
        "id": asset.id, "asset_number": asset.asset_number, "operation_id": asset.operation_id,
        "name": asset.name, "asset_category_id": asset.asset_category_id,
        "description": asset.description, "manufacturer": asset.manufacturer,
        "model": asset.model,
        "serial_number": (asset.serial_number or "").strip() or None,
        "acquisition_date": to_iso(asset.acquisition_date),
        "commissioned_at": asset.commissioned_at, "origin_branch_id": asset.origin_branch_id,
        "current_branch_id": asset.current_branch_id,
        "current_location_id": asset.current_location_id,
        "custodian_user_id": asset.custodian_user_id,
        "responsible_employee_id": asset.responsible_employee_id,
        "supplier_id": asset.supplier_id, "purchase_reference_id": asset.purchase_reference_id,
        "financial_asset_id": asset.financial_asset_id, "status": asset.status.value,
        "condition": asset.condition.value, "criticality": asset.criticality.value,
        "ownership_type": asset.ownership_type.value,
        "warranty_status": asset.warranty_status.value,
        "expected_useful_life_months": asset.expected_useful_life_months,
        "operational_start_date": to_iso(asset.operational_start_date),
        "notes": asset.notes, "created_by_user_id": asset.created_by_user_id,
        "version": asset.version, "created_at": asset.created_at,
        "updated_at": asset.updated_at,
    }


def _hydrate(row: dict) -> Asset:
    data = dict(row)
    data["acquisition_date"] = from_iso(data["acquisition_date"])
    data["operational_start_date"] = from_iso(data["operational_start_date"])
    data["status"] = AssetStatus(data["status"])
    data["condition"] = AssetCondition(data["condition"])
    data["criticality"] = AssetCriticality(data["criticality"])
    data["ownership_type"] = AssetOwnershipType(data["ownership_type"])
    data["warranty_status"] = AssetWarrantyStatus(data["warranty_status"])
    return Asset(**data)


class SqliteAssetRepository(AssetsRepositoryBase):
    def __init__(self, connection) -> None:
        super().__init__(connection)
        self._versions: dict[str, int] = {}

    def _many(self, where: str = "", params: tuple = ()) -> list[Asset]:
        rows = self._query(
            f"SELECT {_COLS} FROM asset_registry {where} ORDER BY asset_number", params)
        assets = [_hydrate(row) for row in rows]
        for asset in assets:
            self._versions[asset.id] = asset.version
        return assets

    def _one(self, where: str, params: tuple) -> Asset | None:
        found = self._many(where, params)
        return found[0] if found else None

    def save(self, asset: Asset) -> None:
        row = _row(asset)
        self._insert(
            f"INSERT INTO asset_registry ({_COLS}) VALUES ({', '.join('?' for _ in _COLUMNS)})",
            tuple(row[c] for c in _COLUMNS), AssetAlreadyExistsError, "Activo")
        self._versions[asset.id] = asset.version

    def update(self, asset: Asset) -> None:
        row = _row(asset)
        assignments = ", ".join(f"{c}=?" for c in _MUTABLE)
        expected = self._versions.get(asset.id)
        if expected is None:
            guard, guard_value = "version < ?", asset.version
        else:
            guard, guard_value = "version = ?", expected
        cursor = self._execute(
            f"UPDATE asset_registry SET {assignments} WHERE id=? AND {guard}",
            tuple(row[c] for c in _MUTABLE) + (asset.id, guard_value))
        if cursor.rowcount == 0:
            if self._query_one("SELECT 1 AS hay FROM asset_registry WHERE id=?",
                               (asset.id,)) is None:
                raise AssetNotFoundError(f"No existe el activo {asset.id}")
            raise AssetConcurrencyError(
                f"El activo {asset.asset_number} cambió desde que se leyó; recárgalo")
        self._versions[asset.id] = asset.version

    def get(self, asset_id: str) -> Asset | None:
        return self._one("WHERE id=?", (asset_id,))

    def get_by_asset_number(self, asset_number: str) -> Asset | None:
        return self._one("WHERE asset_number=?", ((asset_number or "").strip(),))

    def find_by_operation_id(self, operation_id: str) -> Asset | None:
        return self._one("WHERE operation_id=?", (operation_id,))

    def list_by_branch(self, branch_id: str) -> list[Asset]:
        return self._many("WHERE current_branch_id=?", (branch_id,))

    def list_by_custodian(self, user_id: str) -> list[Asset]:
        return self._many("WHERE custodian_user_id=?", (user_id,))

    def list_all(self) -> list[Asset]:
        return self._many()
