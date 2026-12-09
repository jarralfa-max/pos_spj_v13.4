"""Regla pura del bloqueo entre OT y transferencia (decisión del responsable, 2026-12-09)."""

from __future__ import annotations

import pytest

from backend.domain.assets.entities.asset_transfer import AssetTransfer
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import (
    AssetTransferStatus,
    MaintenanceType,
    MaintenanceWorkOrderStatus,
)
from backend.domain.assets.exceptions import (
    AssetTransferNotAllowedError,
    MaintenanceStateInvalidError,
)
from backend.domain.assets.services.maintenance_transfer_policy import (
    ensure_transfer_can_ship,
    ensure_work_order_can_start,
)

S = MaintenanceWorkOrderStatus
T = AssetTransferStatus


def _wo(status: MaintenanceWorkOrderStatus, number: str = "OT-S1-000001",
        asset_id: str = "asset-1") -> MaintenanceWorkOrder:
    return MaintenanceWorkOrder.create(number, asset_id, MaintenanceType.CORRECTIVE, "op",
                                       status=status)


def _transfer(status: AssetTransferStatus, shipped_at: str | None = None) -> AssetTransfer:
    transfer = AssetTransfer.create("asset-1", "b-src", "b-dst", "u-req", "op")
    transfer.status = status
    transfer.shipped_at = shipped_at
    return transfer


class TestStart:
    @pytest.mark.parametrize("status", [T.REQUESTED, T.APPROVED, T.PREPARED, T.RECEIVED,
                                        T.REJECTED, T.CANCELLED])
    def test_allowed_unless_in_transit(self, status):
        ensure_work_order_can_start(_wo(S.ASSIGNED), "AF-1", _transfer(status))

    def test_allowed_without_transfer(self):
        ensure_work_order_can_start(_wo(S.ASSIGNED), "AF-1", None)

    def test_rejected_in_transit_names_order_asset_and_ship_date(self):
        with pytest.raises(MaintenanceStateInvalidError) as exc:
            ensure_work_order_can_start(
                _wo(S.ASSIGNED), "AF-1",
                _transfer(T.IN_TRANSIT, shipped_at="2026-12-09T10:00:00+00:00"))
        message = str(exc.value)
        assert "OT-S1-000001" in message and "AF-1" in message
        assert "en tránsito" in message and "enviada el 2026-12-09" in message

    def test_resume_also_rejected_in_transit(self):
        with pytest.raises(MaintenanceStateInvalidError):
            ensure_work_order_can_start(_wo(S.PAUSED), "AF-1", _transfer(T.IN_TRANSIT))


class TestShip:
    @pytest.mark.parametrize("status, label", [
        (S.IN_PROGRESS, "en proceso"), (S.PAUSED, "en pausa"),
        (S.WAITING_PARTS, "esperando refacciones"),
        (S.WAITING_PROVIDER, "esperando proveedor")])
    def test_rejected_while_order_holds_asset(self, status, label):
        with pytest.raises(AssetTransferNotAllowedError) as exc:
            ensure_transfer_can_ship(_transfer(T.PREPARED), "AF-1", [_wo(status)])
        message = str(exc.value)
        assert f"OT-S1-000001 ({label})" in message and "AF-1" in message
        assert "Complétala o cancélala" in message

    @pytest.mark.parametrize("status", [S.DRAFT, S.REQUESTED, S.APPROVED, S.SCHEDULED,
                                        S.ASSIGNED, S.COMPLETED, S.CLOSED, S.CANCELLED])
    def test_allowed_when_no_order_holds_asset(self, status):
        ensure_transfer_can_ship(_transfer(T.PREPARED), "AF-1", [_wo(status)])

    def test_allowed_without_orders(self):
        ensure_transfer_can_ship(_transfer(T.PREPARED), "AF-1", [])

    def test_orders_of_another_asset_are_ignored(self):
        ensure_transfer_can_ship(_transfer(T.PREPARED), "AF-1",
                                 [_wo(S.IN_PROGRESS, asset_id="asset-2")])

    def test_several_orders_are_all_named(self):
        with pytest.raises(AssetTransferNotAllowedError) as exc:
            ensure_transfer_can_ship(_transfer(T.PREPARED), "AF-1", [
                _wo(S.PAUSED, "OT-S1-000002"), _wo(S.IN_PROGRESS, "OT-S1-000001")])
        message = str(exc.value)
        assert "OT-S1-000001 (en proceso), OT-S1-000002 (en pausa)" in message
        assert "Complétalas o cancélalas" in message
