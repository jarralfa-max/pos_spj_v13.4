"""SqliteAssetTagRepository — implementa ``AssetTagRepositoryPort`` (SDLC-ASSET-010).

``tag_number`` y ``qr_public_token`` son únicos (§88): un choque se traduce a
``AssetTagDuplicateError``; una operación repetida, a ``DuplicateOperationError``.
"""

from __future__ import annotations

from backend.domain.assets.entities.asset_tag import AssetTag
from backend.domain.assets.enums import AssetTagStatus, AssetTagType
from backend.domain.assets.exceptions import AssetTagDuplicateError, AssetTagNotFoundError
from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase

_COLS = ("id, asset_id, tag_number, qr_public_token, tag_type, operation_id, barcode_value,"
         " status, replaces_tag_id, notes, issued_at, printed_at, replaced_at, voided_at")


def _tag(row: dict) -> AssetTag:
    return AssetTag(
        id=row["id"], asset_id=row["asset_id"], tag_number=row["tag_number"],
        qr_public_token=row["qr_public_token"], tag_type=AssetTagType(row["tag_type"]),
        operation_id=row["operation_id"], barcode_value=row["barcode_value"],
        status=AssetTagStatus(row["status"]), replaces_tag_id=row["replaces_tag_id"],
        notes=row["notes"], issued_at=row["issued_at"], printed_at=row["printed_at"],
        replaced_at=row["replaced_at"], voided_at=row["voided_at"])


class SqliteAssetTagRepository(AssetsRepositoryBase):
    def save(self, tag: AssetTag) -> None:
        self._insert(
            f"INSERT INTO asset_tags ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tag.id, tag.asset_id, tag.tag_number, tag.qr_public_token, tag.tag_type.value,
             tag.operation_id, tag.barcode_value, tag.status.value, tag.replaces_tag_id,
             tag.notes, tag.issued_at, tag.printed_at, tag.replaced_at, tag.voided_at),
            AssetTagDuplicateError, "Etiqueta")

    def update(self, tag: AssetTag) -> None:
        cursor = self._execute(
            "UPDATE asset_tags SET barcode_value=?, status=?, notes=?, printed_at=?,"
            " replaced_at=?, voided_at=? WHERE id=?",
            (tag.barcode_value, tag.status.value, tag.notes, tag.printed_at,
             tag.replaced_at, tag.voided_at, tag.id))
        if cursor.rowcount == 0:
            raise AssetTagNotFoundError(f"No existe la etiqueta {tag.id}")

    def _one(self, where: str, params: tuple) -> AssetTag | None:
        row = self._query_one(f"SELECT {_COLS} FROM asset_tags WHERE {where}", params)
        return _tag(row) if row else None

    def get(self, tag_id: str) -> AssetTag | None:
        return self._one("id=?", (tag_id,))

    def get_by_qr_token(self, qr_public_token: str) -> AssetTag | None:
        return self._one("qr_public_token=?", (qr_public_token,))

    def get_by_tag_number(self, tag_number: str) -> AssetTag | None:
        return self._one("tag_number=?", ((tag_number or "").strip(),))

    def list_active_for_asset(self, asset_id: str) -> list[AssetTag]:
        return [_tag(r) for r in self._query(
            f"SELECT {_COLS} FROM asset_tags WHERE asset_id=? AND status=? ORDER BY issued_at",
            (asset_id, AssetTagStatus.ACTIVE.value))]
