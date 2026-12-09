"""Transferencias de activos entre sucursales (SDLC-ASSET-015, migración 497).

Implementa ``AssetTransferRepositoryPort``. Una sola transferencia abierta por
activo (índice único parcial): la segunda choca y se traduce a
``AssetTransferNotAllowedError``. ``update`` sólo escribe si la fila sigue en
el estado con que se leyó (dos personas no avanzan el mismo paso dos veces).
"""

from __future__ import annotations

from backend.domain.assets.entities.asset_transfer import AssetTransfer
from backend.domain.assets.enums import AssetTransferStatus
from backend.domain.assets.exceptions import (
    AssetConcurrencyError,
    AssetTransferNotAllowedError,
    AssetTransferNotFoundError,
)
from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase

OPEN_STATUSES = ("REQUESTED", "APPROVED", "PREPARED", "IN_TRANSIT")

_COLS = ("id", "asset_id", "source_branch_id", "destination_branch_id", "source_location_id",
         "destination_location_id", "requested_by", "operation_id", "approved_by",
         "shipped_by", "received_by", "condition_out", "condition_in", "notes", "status",
         "requested_at", "approved_at", "shipped_at", "received_at", "rejected_by",
         "rejected_at", "returns_to_source")
_MUTABLE = tuple(c for c in _COLS if c not in ("id", "asset_id", "source_branch_id",
                                               "destination_branch_id", "requested_by",
                                               "operation_id", "requested_at"))


def _row(transfer: AssetTransfer) -> dict:
    data = {c: getattr(transfer, c) for c in _COLS}
    data["status"] = transfer.status.value
    data["returns_to_source"] = 1 if transfer.returns_to_source else 0
    return data


def _hydrate(row: dict) -> AssetTransfer:
    data = dict(row)
    data["status"] = AssetTransferStatus(data["status"])
    data["returns_to_source"] = bool(data["returns_to_source"])
    return AssetTransfer(**data)


class SqliteAssetTransferRepository(AssetsRepositoryBase):
    def __init__(self, connection) -> None:
        super().__init__(connection)
        self._loaded_status: dict[str, str] = {}

    def _many(self, where: str = "", params: tuple = (), *,
              limit: int | None = None) -> list[AssetTransfer]:
        tail = f" LIMIT {int(limit)}" if limit else ""
        rows = self._query(f"SELECT {', '.join(_COLS)} FROM asset_transfers {where}"
                           f" ORDER BY requested_at DESC, rowid DESC{tail}", params)
        transfers = [_hydrate(r) for r in rows]
        for transfer in transfers:
            self._loaded_status[transfer.id] = transfer.status.value
        return transfers

    def save(self, transfer: AssetTransfer) -> None:
        row = _row(transfer)
        self._insert(
            f"INSERT INTO asset_transfers ({', '.join(_COLS)})"
            f" VALUES ({', '.join('?' for _ in _COLS)})",
            tuple(row[c] for c in _COLS), AssetTransferNotAllowedError,
            "Transferencia abierta del activo")
        self._loaded_status[transfer.id] = transfer.status.value

    def update(self, transfer: AssetTransfer) -> None:
        row = _row(transfer)
        expected = self._loaded_status.get(transfer.id)
        if expected is None:
            raise AssetConcurrencyError("La transferencia no se leyó antes de actualizarla")
        cursor = self._execute(
            f"UPDATE asset_transfers SET {', '.join(f'{c}=?' for c in _MUTABLE)}"
            " WHERE id=? AND status=?",
            tuple(row[c] for c in _MUTABLE) + (transfer.id, expected))
        if cursor.rowcount == 0:
            if self.get(transfer.id) is None:
                raise AssetTransferNotFoundError(f"No existe la transferencia {transfer.id}")
            raise AssetConcurrencyError("La transferencia cambió desde que se leyó; recárgala")
        self._loaded_status[transfer.id] = transfer.status.value

    def get(self, transfer_id: str) -> AssetTransfer | None:
        found = self._many("WHERE id=?", (transfer_id,))
        return found[0] if found else None

    def find_by_operation_id(self, operation_id: str) -> AssetTransfer | None:
        found = self._many("WHERE operation_id=?", (operation_id,))
        return found[0] if found else None

    def get_open_for_asset(self, asset_id: str) -> AssetTransfer | None:
        marks = ",".join("?" for _ in OPEN_STATUSES)
        found = self._many(f"WHERE asset_id=? AND status IN ({marks})",
                           (asset_id, *OPEN_STATUSES))
        return found[0] if found else None

    def list_pending_for_branch(self, branch_id: str) -> list[AssetTransfer]:
        marks = ",".join("?" for _ in OPEN_STATUSES)
        return self._many(
            f"WHERE (source_branch_id=? OR destination_branch_id=?) AND status IN ({marks})",
            (branch_id, branch_id, *OPEN_STATUSES))

    def list_recent(self, *, limit: int = 200) -> list[AssetTransfer]:
        return self._many(limit=limit)
