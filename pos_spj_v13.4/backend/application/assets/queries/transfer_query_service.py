"""Consultas de transferencias de activos (SDLC-ASSET-015).

Transferencias abiertas y recientes que tocan alguna sucursal del alcance del
usuario, con nombres legibles (nunca un UUID en pantalla), y las opciones del
diálogo de solicitud (activos transferibles y sucursales de destino).
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.application.assets.scopes import (
    AssetDataScope,
    is_unrestricted,
    scope_covers_asset,
    scope_covers_branch,
)
from backend.domain.assets.enums import AssetStatus

STATUS_LABELS = {
    "REQUESTED": "Solicitada", "APPROVED": "Aprobada", "PREPARED": "Preparada",
    "IN_TRANSIT": "En tránsito", "RECEIVED": "Recibida", "REJECTED": "Rechazada",
    "CANCELLED": "Cancelada",
}


@dataclass(frozen=True, slots=True)
class TransferRowDTO:
    id: str
    asset_id: str
    asset_number: str
    asset_name: str
    source_branch_name: str
    destination_branch_name: str
    status: str
    status_label: str
    requested_by_name: str
    requested_at: str
    returns_to_source: bool = False


class AssetTransferQueryService:
    def __init__(self, assets, transfers, *, names=None) -> None:
        self._assets = assets
        self._transfers = transfers
        self._names = names

    def _branch(self, branch_id: str | None) -> str:
        if branch_id and self._names is not None:
            return self._names.branch_name(branch_id) or "—"
        return "—"

    def _user(self, user_id: str | None) -> str:
        if user_id and self._names is not None:
            return self._names.user_name(user_id) or "—"
        return "—"

    @staticmethod
    def _covers(scope: AssetDataScope, transfer) -> bool:
        return (is_unrestricted(scope)
                or scope_covers_branch(scope, transfer.source_branch_id)
                or scope_covers_branch(scope, transfer.destination_branch_id))

    def list_recent(self, *, scope: AssetDataScope, open_only: bool = False
                    ) -> list[TransferRowDTO]:
        rows = []
        for transfer in self._transfers.list_recent():
            if open_only and transfer.status.value not in ("REQUESTED", "APPROVED",
                                                           "PREPARED", "IN_TRANSIT"):
                continue
            if not self._covers(scope, transfer):
                continue
            asset = self._assets.get(transfer.asset_id)
            rows.append(TransferRowDTO(
                id=transfer.id, asset_id=transfer.asset_id,
                asset_number=asset.asset_number if asset else "—",
                asset_name=asset.name if asset else "—",
                source_branch_name=self._branch(transfer.source_branch_id),
                destination_branch_name=self._branch(transfer.destination_branch_id),
                status=transfer.status.value,
                status_label=STATUS_LABELS.get(transfer.status.value, transfer.status.value),
                requested_by_name=self._user(transfer.requested_by),
                requested_at=transfer.requested_at,
                returns_to_source=transfer.returns_to_source))
        return rows

    def transferable_assets(self, *, scope: AssetDataScope) -> list[tuple[str, str]]:
        return [(a.id, f"{a.asset_number} · {a.name}") for a in self._assets.list_all()
                if a.status in (AssetStatus.AVAILABLE, AssetStatus.OUT_OF_SERVICE)
                and scope_covers_asset(scope, a)]

    def destination_branches(self, *, scope: AssetDataScope) -> list[tuple[str, str]]:
        if self._names is None or not hasattr(self._names, "branches"):
            return []
        return [(branch_id, name) for branch_id, name in self._names.branches()
                if scope_covers_branch(scope, branch_id)]
