"""SDLC-ASSET-015/016 — bloqueo entre OT y transferencia (decisión del responsable, 2026-12-09).

Sobre SQLite real con la cadena completa de migraciones. El bloqueo aplica sólo cuando
el activo ya salió, en los dos sentidos:

- No se inicia una OT mientras haya una transferencia del activo EN TRÁNSITO.
  Solicitada, aprobada o preparada no bloquea; recibida, rechazada o cancelada tampoco.
- No se envía una transferencia mientras una OT retenga al activo (en proceso, en
  pausa o esperando). Completada, cancelada, sin iniciar o sin OT: se envía.
- El rechazo nombra la OT o la transferencia que bloquea y no cambia nada.
"""

from __future__ import annotations

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.integrations.procurement_supplier_lookup import (
    ProcurementSupplierLookup,
)
from backend.application.assets.use_cases import (
    ApproveAssetTransferUseCase,
    ApproveMaintenanceWorkOrderUseCase,
    AssignMaintenanceWorkOrderUseCase,
    CancelAssetTransferUseCase,
    CancelMaintenanceWorkOrderUseCase,
    CompleteMaintenanceWorkOrderUseCase,
    CreateCorrectiveWorkOrderUseCase,
    PauseMaintenanceWorkOrderUseCase,
    PrepareAssetTransferUseCase,
    ReceiveTransferredAssetUseCase,
    RejectAssetTransferUseCase,
    RequestAssetTransferUseCase,
    ShipAssetTransferUseCase,
    StartMaintenanceWorkOrderUseCase,
)
from backend.domain.assets.enums import AssetStatus, AssetTransferStatus
from backend.infrastructure.db.repositories.assets import (
    SqliteAssetRepository,
    SqliteAssetTransferRepository,
    SqliteMaintenanceWorkOrderRepository,
)
from tests.integration._assets_harness import (
    branch,
    build,
    copy_of,
    create_available_asset,
    ctx,
    employee,
    migrated_connection,
)


@pytest.fixture(scope="module")
def _migrated():
    conn = migrated_connection()
    yield conn
    conn.close()


@pytest.fixture
def conn(_migrated):
    mem = copy_of(_migrated)
    yield mem
    mem.close()


def _uc(conn, cls):
    return build(conn, cls, employee_lookup=HrEmployeeLookup(conn),
                 supplier_lookup=ProcurementSupplierLookup(conn))


def _assigned_wo(conn, asset_id, tech) -> str:
    created = _uc(conn, CreateCorrectiveWorkOrderUseCase).execute(
        ctx(user="u-req"), asset_id, reported_issue="No enfría")
    assert created.success, created.message
    wo_id = created.entity_id
    assert _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user="u-boss"), wo_id).success
    assigned = _uc(conn, AssignMaintenanceWorkOrderUseCase).execute(
        ctx(user="u-boss"), wo_id, employee_id=tech)
    assert assigned.success, assigned.message
    return wo_id


def _wo_step(conn, cls, wo_id, **kwargs):
    reason = kwargs.pop("reason", "")
    return _uc(conn, cls).execute(ctx(user="u-boss", reason=reason), wo_id, **kwargs)


def _transfer_step(conn, cls, tid, *, user="u-wh", reason=""):
    return build(conn, cls).execute(ctx(user=user, reason=reason), tid)


def _transfer_until(conn, asset_id, dest, status: str) -> str:
    """Lleva una transferencia nueva hasta ``status`` (REQUESTED…IN_TRANSIT)."""
    r = build(conn, RequestAssetTransferUseCase).execute(
        ctx(user="u-req"), asset_id, destination_branch_id=dest)
    assert r.success, r.message
    tid = r.entity_id
    path = (("APPROVED", ApproveAssetTransferUseCase, "u-boss"),
            ("PREPARED", PrepareAssetTransferUseCase, "u-wh"),
            ("IN_TRANSIT", ShipAssetTransferUseCase, "u-wh"))
    for reached, cls, user in path:
        if _transfer(conn, tid).status.value == status:
            break
        step = _transfer_step(conn, cls, tid, user=user)
        assert step.success, step.message
        assert _transfer(conn, tid).status.value == reached
    assert _transfer(conn, tid).status.value == status
    return tid


def _transfer(conn, tid):
    return SqliteAssetTransferRepository(conn).get(tid)


def _wo(conn, wo_id):
    return SqliteMaintenanceWorkOrderRepository(conn).get(wo_id)


def _asset(conn, asset_id):
    return SqliteAssetRepository(conn).get(asset_id)


def _setup(conn):
    src, dst = branch(conn), branch(conn)
    return src, dst, create_available_asset(conn, src), employee(conn, src)


class TestStartWorkOrderWithTransfer:
    @pytest.mark.parametrize("status", ["REQUESTED", "APPROVED", "PREPARED"])
    def test_start_allowed_while_transfer_has_not_left(self, conn, status):
        _, dst, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        tid = _transfer_until(conn, asset_id, dst, status)

        r = _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert r.success, r.message
        assert _asset(conn, asset_id).status is AssetStatus.IN_MAINTENANCE
        assert _transfer(conn, tid).status.value == status

    def test_start_rejected_while_in_transit(self, conn):
        src, dst, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        number = _wo(conn, wo_id).work_order_number
        asset_number = _asset(conn, asset_id).asset_number
        tid = _transfer_until(conn, asset_id, dst, "IN_TRANSIT")

        r = _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert not r.success
        assert r.error_code == "INVALID"
        assert number in r.message and asset_number in r.message
        assert "en tránsito" in r.message and "transferencia" in r.message
        # Nada cambia: ni la OT, ni el activo, ni la transferencia.
        assert _wo(conn, wo_id).status.value == "ASSIGNED"
        asset = _asset(conn, asset_id)
        assert asset.status is AssetStatus.AVAILABLE and asset.current_branch_id == src
        assert _transfer(conn, tid).status is AssetTransferStatus.IN_TRANSIT

    @pytest.mark.parametrize("outcome", ["RECEIVED", "REJECTED"])
    def test_start_allowed_after_transit_ends(self, conn, outcome):
        _, dst, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        tid = _transfer_until(conn, asset_id, dst, "IN_TRANSIT")
        assert not _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success

        cls = ReceiveTransferredAssetUseCase if outcome == "RECEIVED" else RejectAssetTransferUseCase
        done = _transfer_step(conn, cls, tid, user="u-dst", reason="Llegó dañado")
        assert done.success, done.message
        assert _transfer(conn, tid).status.value == outcome

        r = _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert r.success, r.message
        assert _asset(conn, asset_id).status is AssetStatus.IN_MAINTENANCE

    def test_start_allowed_after_transfer_cancelled(self, conn):
        _, dst, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        tid = _transfer_until(conn, asset_id, dst, "APPROVED")
        assert _transfer_step(conn, CancelAssetTransferUseCase, tid, reason="Ya no").success

        r = _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert r.success, r.message
        assert _asset(conn, asset_id).status is AssetStatus.IN_MAINTENANCE


class TestShipTransferWithWorkOrder:
    @pytest.mark.parametrize("waiting_for, label", [
        (None, "en proceso"), ("", "en pausa"), ("PARTS", "esperando refacciones"),
        ("PROVIDER", "esperando proveedor")])
    def test_ship_rejected_while_work_order_holds_asset(self, conn, waiting_for, label):
        src, dst, asset_id, tech = _setup(conn)
        tid = _transfer_until(conn, asset_id, dst, "PREPARED")
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
        if waiting_for is not None:
            assert _wo_step(conn, PauseMaintenanceWorkOrderUseCase, wo_id,
                            waiting_for=waiting_for).success
        number = _wo(conn, wo_id).work_order_number

        r = _transfer_step(conn, ShipAssetTransferUseCase, tid)
        assert not r.success
        assert r.error_code == "INVALID"
        assert f"{number} ({label})" in r.message
        assert "No se puede enviar la transferencia" in r.message
        # Nada cambia: la transferencia sigue preparada y el activo en mantenimiento.
        transfer = _transfer(conn, tid)
        assert transfer.status is AssetTransferStatus.PREPARED and transfer.shipped_by is None
        asset = _asset(conn, asset_id)
        assert asset.status is AssetStatus.IN_MAINTENANCE and asset.current_branch_id == src

    @pytest.mark.parametrize("end", ["COMPLETE", "CANCEL"])
    def test_ship_allowed_after_work_order_ends(self, conn, end):
        _, dst, asset_id, tech = _setup(conn)
        tid = _transfer_until(conn, asset_id, dst, "APPROVED")
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _wo_step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
        assert _transfer_step(conn, PrepareAssetTransferUseCase, tid).success
        assert not _transfer_step(conn, ShipAssetTransferUseCase, tid).success

        if end == "COMPLETE":
            done = _wo_step(conn, CompleteMaintenanceWorkOrderUseCase, wo_id,
                            resolution="Reparado")
        else:
            done = _wo_step(conn, CancelMaintenanceWorkOrderUseCase, wo_id,
                            reason="Se repara en destino")
        assert done.success, done.message
        assert _asset(conn, asset_id).status is AssetStatus.AVAILABLE

        r = _transfer_step(conn, ShipAssetTransferUseCase, tid)
        assert r.success, r.message
        assert _transfer(conn, tid).status is AssetTransferStatus.IN_TRANSIT

    def test_ship_allowed_without_work_order(self, conn):
        _, dst, asset_id, _ = _setup(conn)
        tid = _transfer_until(conn, asset_id, dst, "PREPARED")
        r = _transfer_step(conn, ShipAssetTransferUseCase, tid)
        assert r.success, r.message

    def test_ship_allowed_with_unstarted_work_order(self, conn):
        """Una OT asignada pero sin iniciar no retiene al activo: no bloquea."""
        _, dst, asset_id, tech = _setup(conn)
        _assigned_wo(conn, asset_id, tech)
        tid = _transfer_until(conn, asset_id, dst, "PREPARED")
        r = _transfer_step(conn, ShipAssetTransferUseCase, tid)
        assert r.success, r.message
