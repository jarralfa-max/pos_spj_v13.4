"""ASSET-3 — Asset aggregate lifecycle (registration, commissioning, status/condition transitions)."""

from datetime import date

import pytest

from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.enums import AssetCondition, AssetCriticality, AssetStatus
from backend.domain.assets.exceptions import AssetDomainError, AssetStateInvalidError


def _asset(**extra) -> Asset:
    return Asset.create("ACT-000001", "Refrigerador vertical", "cat-1", "op-1",
                        created_by_user_id="u1", origin_branch_id="br-1", **extra)


class TestAssetCreate:
    def test_create_defaults(self):
        a = _asset()
        assert a.status is AssetStatus.DRAFT
        assert a.condition is AssetCondition.NEW
        assert a.criticality is AssetCriticality.MEDIUM
        assert a.current_branch_id == "br-1"

    def test_create_requires_asset_number(self):
        with pytest.raises(AssetDomainError):
            Asset.create("", "x", "cat-1", "op-1")

    def test_create_requires_category(self):
        with pytest.raises(AssetDomainError):
            Asset.create("ACT-1", "x", "", "op-1")


class TestAssetLifecycle:
    def test_commission_from_draft(self):
        a = _asset()
        a.commission(operational_start_date=date(2026, 1, 1))
        assert a.status is AssetStatus.AVAILABLE
        assert a.commissioned_at is not None
        assert a.operational_start_date == date(2026, 1, 1)

    def test_commission_twice_fails(self):
        a = _asset()
        a.commission()
        with pytest.raises(AssetStateInvalidError):
            a.commission()

    def test_suspend_and_reactivate(self):
        a = _asset()
        a.commission()
        a.suspend("mantenimiento externo")
        assert a.status is AssetStatus.OUT_OF_SERVICE
        a.reactivate()
        assert a.status is AssetStatus.AVAILABLE

    def test_suspend_from_draft_fails(self):
        a = _asset()
        with pytest.raises(AssetStateInvalidError):
            a.suspend()

    def test_reactivate_requires_out_of_service(self):
        a = _asset()
        a.commission()
        with pytest.raises(AssetStateInvalidError):
            a.reactivate()

    def test_change_condition_and_criticality(self):
        a = _asset()
        a.change_condition(AssetCondition.FAIR)
        a.change_criticality(AssetCriticality.HIGH)
        assert a.condition is AssetCondition.FAIR
        assert a.criticality is AssetCriticality.HIGH

    def test_relocate_updates_location_within_branch(self):
        # SDLC-ASSET-008: cambiar de sucursal sólo por transferencia
        # (ver test_asset_domain_sod_and_flow.py).
        a = _asset()
        a.relocate("br-1", "loc-9")
        assert a.current_branch_id == "br-1"
        assert a.current_location_id == "loc-9"

    def test_is_available_for_assignment(self):
        a = _asset()
        assert a.is_available_for_assignment() is False
        a.commission()
        assert a.is_available_for_assignment() is True


class TestAssetMaintenanceStatus:
    """Decisión del responsable 2026-12-08: una OT iniciada lleva el activo a
    IN_MAINTENANCE por la máquina de estados y al terminar regresa al previo."""

    @pytest.mark.parametrize("start", [AssetStatus.AVAILABLE, AssetStatus.ASSIGNED,
                                       AssetStatus.IN_USE, AssetStatus.OUT_OF_SERVICE])
    def test_enter_returns_previous_and_leave_restores_it(self, start):
        a = _asset()
        a.status = start
        version = a.version
        previous = a.enter_maintenance()
        assert previous is start and a.status is AssetStatus.IN_MAINTENANCE
        assert a.version == version + 1
        a.leave_maintenance(previous)
        assert a.status is start and a.version == version + 2

    @pytest.mark.parametrize("start", [AssetStatus.DRAFT, AssetStatus.LOANED,
                                       AssetStatus.MISSING, AssetStatus.DISPOSAL_PENDING,
                                       AssetStatus.DISPOSED, AssetStatus.SOLD,
                                       AssetStatus.IN_MAINTENANCE])
    def test_enter_rejected_from_non_maintainable_status(self, start):
        a = _asset()
        a.status = start
        with pytest.raises(AssetStateInvalidError, match="no puede entrar a mantenimiento"):
            a.enter_maintenance()
        assert a.status is start

    def test_loaned_asset_hints_to_return_the_loan(self):
        a = _asset()
        a.status = AssetStatus.LOANED
        with pytest.raises(AssetStateInvalidError, match="devuelve primero el préstamo"):
            a.enter_maintenance()

    def test_leave_requires_in_maintenance(self):
        a = _asset()
        a.commission()
        with pytest.raises(AssetStateInvalidError, match="no está en mantenimiento"):
            a.leave_maintenance(AssetStatus.AVAILABLE)

    def test_leave_never_restores_to_a_non_maintainable_status(self):
        a = _asset()
        a.commission()
        a.enter_maintenance()
        with pytest.raises(AssetStateInvalidError):
            a.leave_maintenance(AssetStatus.DISPOSED)
        assert a.status is AssetStatus.IN_MAINTENANCE

    def test_custodian_is_kept_through_maintenance(self):
        a = _asset()
        a.commission()
        a.assign_custody(user_id="u-9", employee_id=None)
        previous = a.enter_maintenance()
        a.leave_maintenance(previous)
        assert a.status is AssetStatus.ASSIGNED and a.custodian_user_id == "u-9"
