"""SDLC-ASSET-015 — transferencias de activos entre sucursales sobre SQLite real.

Ciclo solicitar → aprobar → preparar → enviar → recibir (el activo cambia de
sucursal sólo al recibir), segregación de funciones, alcance sobre ambas
sucursales, una sola transferencia abierta por activo (restricción en BD),
rechazo en tránsito que regresa al origen, denegación sin permiso, doble envío
y bloqueo de custodia/préstamo mientras haya una transferencia abierta.
"""

from __future__ import annotations

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.transfer_query_service import AssetTransferQueryService
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import (
    ApproveAssetTransferUseCase,
    AssignAssetUseCase,
    CancelAssetTransferUseCase,
    PrepareAssetTransferUseCase,
    ReceiveTransferredAssetUseCase,
    RejectAssetTransferUseCase,
    RequestAssetTransferUseCase,
    ShipAssetTransferUseCase,
    SuspendAssetUseCase,
)
from backend.domain.assets.entities.asset_location import AssetLocation
from backend.domain.assets.entities.asset_transfer import AssetTransfer
from backend.domain.assets.enums import AssetLocationType
from backend.domain.assets.events import AssetEvents
from backend.infrastructure.db.repositories.assets import (
    SqliteAssetLocationRepository,
    SqliteAssetRepository,
    SqliteAssetTransferRepository,
)
from backend.shared.ids import new_uuid
from tests.integration._assets_harness import (
    Checker,
    Scope,
    branch,
    build,
    copy_of,
    count,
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


def _request(conn, asset_id, dest, *, user="u-req", **kw):
    return build(conn, RequestAssetTransferUseCase, **kw).execute(
        ctx(user=user), asset_id, destination_branch_id=dest)


def _to_in_transit(conn, asset_id, dest):
    r = _request(conn, asset_id, dest)
    assert r.success, r.message
    tid = r.entity_id
    for cls, user in ((ApproveAssetTransferUseCase, "u-boss"),
                      (PrepareAssetTransferUseCase, "u-wh"),
                      (ShipAssetTransferUseCase, "u-wh")):
        step = build(conn, cls).execute(ctx(user=user), tid)
        assert step.success, step.message
    return tid


class TestTransferCycle:
    def test_full_cycle_moves_asset_only_on_receive(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        tid = _to_in_transit(conn, asset_id, dst)
        assert SqliteAssetRepository(conn).get(asset_id).current_branch_id == src

        r = build(conn, ReceiveTransferredAssetUseCase).execute(ctx(user="u-dst"), tid)
        assert r.success, r.message
        assert SqliteAssetRepository(conn).get(asset_id).current_branch_id == dst
        transfer = SqliteAssetTransferRepository(conn).get(tid)
        assert transfer.status.value == "RECEIVED" and transfer.received_by == "u-dst"
        events = {row[0] for row in conn.execute("SELECT event_name FROM asset_outbox")}
        assert {AssetEvents.ASSET_TRANSFER_REQUESTED, AssetEvents.ASSET_TRANSFER_APPROVED,
                AssetEvents.ASSET_TRANSFER_SHIPPED,
                AssetEvents.ASSET_TRANSFER_RECEIVED} <= events
        assert count(conn, "SELECT COUNT(*) FROM asset_audit_log WHERE entity_id=?",
                     (tid,)) == 5

    @pytest.mark.parametrize("suspended", [False, True])
    def test_status_never_changes_and_location_updates_on_receive(self, conn, suspended):
        """Decisión del responsable 2026-12-08: una transferencia no cambia el estado
        del activo; la sucursal y la ubicación de destino se aplican al RECIBIR."""
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        if suspended:
            assert build(conn, SuspendAssetUseCase).execute(
                ctx(reason="Pantalla rota"), asset_id).success
        status = SqliteAssetRepository(conn).get(asset_id).status
        location = AssetLocation.create(dst, f"L{new_uuid()[-6:]}", "Bodega destino",
                                        AssetLocationType.BRANCH)
        SqliteAssetLocationRepository(conn).save(location)
        conn.commit()

        r = build(conn, RequestAssetTransferUseCase).execute(
            ctx(user="u-req"), asset_id, destination_branch_id=dst,
            destination_location_id=location.id)
        assert r.success, r.message
        tid = r.entity_id
        for cls, user in ((ApproveAssetTransferUseCase, "u-boss"),
                          (PrepareAssetTransferUseCase, "u-wh"),
                          (ShipAssetTransferUseCase, "u-wh")):
            assert build(conn, cls).execute(ctx(user=user), tid).success
            asset = SqliteAssetRepository(conn).get(asset_id)
            assert asset.status is status
            assert (asset.current_branch_id, asset.current_location_id) == (src, None)

        assert build(conn, ReceiveTransferredAssetUseCase).execute(ctx(user="u-dst"), tid).success
        asset = SqliteAssetRepository(conn).get(asset_id)
        assert asset.status is status
        assert (asset.current_branch_id, asset.current_location_id) == (dst, location.id)

    def test_requester_cannot_approve_or_receive(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        tid = _request(conn, asset_id, dst).entity_id
        denied = build(conn, ApproveAssetTransferUseCase).execute(ctx(user="u-req"), tid)
        assert not denied.success and denied.error_code == "SEGREGATION_OF_DUTIES"

        build(conn, CancelAssetTransferUseCase).execute(ctx(user="u-req", reason="x"), tid)
        tid2 = _to_in_transit(conn, asset_id, dst)
        own = build(conn, ReceiveTransferredAssetUseCase).execute(ctx(user="u-req"), tid2)
        assert not own.success and own.error_code == "SEGREGATION_OF_DUTIES"
        assert SqliteAssetRepository(conn).get(asset_id).current_branch_id == src

    def test_reject_in_transit_returns_to_source(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        tid = _to_in_transit(conn, asset_id, dst)
        r = build(conn, RejectAssetTransferUseCase).execute(
            ctx(user="u-dst", reason="Llegó dañado"), tid)
        assert r.success, r.message
        transfer = SqliteAssetTransferRepository(conn).get(tid)
        assert transfer.status.value == "REJECTED" and transfer.returns_to_source
        assert SqliteAssetRepository(conn).get(asset_id).current_branch_id == src
        # Cerrada: el activo admite una nueva transferencia.
        assert _request(conn, asset_id, dst).success

    def test_in_transit_cannot_be_cancelled(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        tid = _to_in_transit(conn, asset_id, dst)
        r = build(conn, CancelAssetTransferUseCase).execute(ctx(user="u-req", reason="x"), tid)
        assert not r.success


class TestScopeAndPermissions:
    def test_request_needs_scope_on_both_branches(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        only_source = _request(conn, asset_id, dst, scope=Scope([src]))
        assert not only_source.success and only_source.error_code == "PERMISSION_DENIED"
        assert count(conn, "SELECT COUNT(*) FROM asset_transfers") == 0
        assert _request(conn, asset_id, dst, scope=Scope([src, dst])).success

    def test_receive_needs_destination_scope(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        tid = _to_in_transit(conn, asset_id, dst)
        r = build(conn, ReceiveTransferredAssetUseCase, scope=Scope([src])).execute(
            ctx(user="u-dst"), tid)
        assert not r.success and r.error_code == "PERMISSION_DENIED"
        assert SqliteAssetRepository(conn).get(asset_id).current_branch_id == src

    def test_denied_without_permission(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        r = _request(conn, asset_id, dst, checker=Checker({AssetPermissions.VIEW}))
        assert not r.success and r.error_code == "PERMISSION_DENIED"


class TestIntegrity:
    def test_only_one_open_transfer_per_asset(self, conn):
        src, dst, other = branch(conn), branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        assert _request(conn, asset_id, dst).success
        second = _request(conn, asset_id, other)
        assert not second.success
        # La restricción vive en la BD, no sólo en el caso de uso.
        repo = SqliteAssetTransferRepository(conn)
        with pytest.raises(Exception):
            repo.save(AssetTransfer.create(asset_id, src, other, "u-x", new_uuid()))
        assert count(conn, "SELECT COUNT(*) FROM asset_transfers WHERE asset_id=?",
                     (asset_id,)) == 1

    def test_double_submit_is_idempotent(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        uc = build(conn, RequestAssetTransferUseCase)
        op = ctx(user="u-req")
        first = uc.execute(op, asset_id, destination_branch_id=dst)
        again = uc.execute(op, asset_id, destination_branch_id=dst)
        assert first.success and first.entity_id == again.entity_id
        assert count(conn, "SELECT COUNT(*) FROM asset_transfers") == 1

    def test_open_transfer_blocks_custody(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        assert _request(conn, asset_id, dst).success
        ana = employee(conn, src)
        r = build(conn, AssignAssetUseCase, employee_lookup=HrEmployeeLookup(conn)).execute(
            ctx(), asset_id, employee_id=ana)
        assert not r.success
        assert count(conn, "SELECT COUNT(*) FROM asset_assignments") == 0

    def test_assigned_asset_cannot_be_transferred(self, conn):
        src, dst = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        ana = employee(conn, src)
        assert build(conn, AssignAssetUseCase, employee_lookup=HrEmployeeLookup(conn)).execute(
            ctx(), asset_id, employee_id=ana).success
        assert not _request(conn, asset_id, dst).success


class TestQuery:
    def test_list_recent_respects_scope(self, conn):
        from backend.infrastructure.db.repositories.assets.display_names import (
            SqliteAssetDisplayNames,
        )

        src, dst, far = branch(conn), branch(conn), branch(conn)
        asset_id = create_available_asset(conn, src)
        assert _request(conn, asset_id, dst).success
        service = AssetTransferQueryService(SqliteAssetRepository(conn),
                                            SqliteAssetTransferRepository(conn),
                                            names=SqliteAssetDisplayNames(conn))
        mine = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=(dst,))
        other = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=(far,))
        assert len(service.list_recent(scope=mine, open_only=True)) == 1
        assert service.list_recent(scope=other) == []
