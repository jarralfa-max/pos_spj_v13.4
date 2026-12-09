"""SDLC-ASSET-016 — el activo durante la OT (decisión del responsable, 2026-12-08).

Sobre SQLite real con la cadena completa de migraciones (incluida la 500):

- Al INICIAR una OT el activo pasa a IN_MAINTENANCE por su máquina de estados y la
  OT guarda el estado previo; pausar o esperar no lo libera.
- Al COMPLETAR la OT regresa al estado previo (cerrarla ya no cambia nada).
- Varias OT abiertas: el activo regresa sólo con la última, al estado previo a la
  primera.
- Cancelar una OT iniciada también restaura; cancelar una sin iniciar no toca nada.
- Si el estado no admite mantenimiento (préstamo, baja), iniciar se rechaza con un
  mensaje claro y nada cambia.
- Si alguien cambió el estado mientras tanto, al terminar no se pisa (sólo auditoría).
- Auditoría ``MAINTENANCE_ENTER``/``MAINTENANCE_EXIT`` y evento
  ``ASSET_STATUS_CHANGED`` en la misma transacción.
"""

from __future__ import annotations

import importlib
import json
import sqlite3

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.integrations.procurement_supplier_lookup import (
    ProcurementSupplierLookup,
)
from backend.application.assets.use_cases import (
    ApproveMaintenanceWorkOrderUseCase,
    AssignAssetUseCase,
    AssignMaintenanceWorkOrderUseCase,
    CancelMaintenanceWorkOrderUseCase,
    CloseMaintenanceWorkOrderUseCase,
    CompleteMaintenanceWorkOrderUseCase,
    CreateCorrectiveWorkOrderUseCase,
    LoanAssetUseCase,
    PauseMaintenanceWorkOrderUseCase,
    StartMaintenanceWorkOrderUseCase,
    SuspendAssetUseCase,
)
from backend.domain.assets.enums import AssetStatus
from backend.domain.assets.events import AssetEvents
from backend.infrastructure.db.repositories.assets import (
    SqliteAssetRepository,
    SqliteMaintenanceWorkOrderRepository,
)
from tests.integration._assets_harness import (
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


def _step(conn, cls, wo_id, **kwargs):
    reason = kwargs.pop("reason", "")
    return _uc(conn, cls).execute(ctx(user="u-boss", reason=reason), wo_id, **kwargs)


def _complete(conn, wo_id):
    return _step(conn, CompleteMaintenanceWorkOrderUseCase, wo_id, resolution="Reparado")


def _status(conn, asset_id) -> AssetStatus:
    return SqliteAssetRepository(conn).get(asset_id).status


def _status_events(conn, asset_id) -> list[dict]:
    rows = conn.execute("SELECT payload_json FROM asset_outbox WHERE event_name=?"
                        " AND entity_id=? ORDER BY created_at, rowid",
                        (AssetEvents.ASSET_STATUS_CHANGED, asset_id)).fetchall()
    return [json.loads(r[0]) for r in rows]


def _asset_actions(conn, asset_id) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT action FROM asset_audit_log WHERE entity_type='ASSET' AND entity_id=?"
        " AND action LIKE 'MAINTENANCE_%' ORDER BY occurred_at, rowid", (asset_id,))]


def _setup(conn):
    b = branch(conn)
    return b, create_available_asset(conn, b), employee(conn, b)


class TestStartAndComplete:
    def test_start_holds_asset_and_complete_restores_it(self, conn):
        _, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE   # asignar no cambia el activo

        r = _step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert r.success, r.message
        assert _status(conn, asset_id) is AssetStatus.IN_MAINTENANCE
        wo = SqliteMaintenanceWorkOrderRepository(conn).get(wo_id)
        assert wo.asset_status_before_maintenance is AssetStatus.AVAILABLE

        for kwargs in ({}, {"waiting_for": "PARTS"}):        # pausa y espera no liberan
            assert _step(conn, PauseMaintenanceWorkOrderUseCase, wo_id, **kwargs).success
            assert _status(conn, asset_id) is AssetStatus.IN_MAINTENANCE
            assert _step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
            assert _status(conn, asset_id) is AssetStatus.IN_MAINTENANCE

        r = _complete(conn, wo_id)
        assert r.success, r.message
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE
        assert _step(conn, CloseMaintenanceWorkOrderUseCase, wo_id).success
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE

        assert _asset_actions(conn, asset_id) == ["MAINTENANCE_ENTER", "MAINTENANCE_EXIT"]
        events = _status_events(conn, asset_id)
        assert [(e["previous_status"], e["new_status"]) for e in events] == [
            ("AVAILABLE", "IN_MAINTENANCE"), ("IN_MAINTENANCE", "AVAILABLE")]
        assert all(e["work_order_id"] == wo_id for e in events)
        # Auditoría y evento en la MISMA operación que el paso de la OT.
        start_op = conn.execute(
            "SELECT operation_id FROM asset_audit_log WHERE entity_id=? AND action="
            "'WORK_ORDER_START'", (wo_id,)).fetchone()[0]
        assert events[0]["operation_id"] == start_op

    def test_assigned_asset_returns_to_custody_with_its_custodian(self, conn):
        b, asset_id, tech = _setup(conn)
        holder = employee(conn, b, name="Beto")
        assert build(conn, AssignAssetUseCase, employee_lookup=HrEmployeeLookup(conn)).execute(
            ctx(), asset_id, employee_id=holder).success
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
        assert _status(conn, asset_id) is AssetStatus.IN_MAINTENANCE
        assert _complete(conn, wo_id).success
        asset = SqliteAssetRepository(conn).get(asset_id)
        assert asset.status is AssetStatus.ASSIGNED and asset.responsible_employee_id == holder

    def test_suspended_asset_returns_out_of_service(self, conn):
        _, asset_id, tech = _setup(conn)
        assert build(conn, SuspendAssetUseCase).execute(
            ctx(reason="Falla eléctrica"), asset_id).success
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
        assert _complete(conn, wo_id).success
        assert _status(conn, asset_id) is AssetStatus.OUT_OF_SERVICE


class TestSeveralOpenOrders:
    def test_asset_returns_only_with_the_last_order_to_the_first_previous(self, conn):
        _, asset_id, tech = _setup(conn)
        first = _assigned_wo(conn, asset_id, tech)
        second = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, first).success
        assert _step(conn, StartMaintenanceWorkOrderUseCase, second).success
        joined = SqliteMaintenanceWorkOrderRepository(conn).get(second)
        assert joined.asset_status_before_maintenance is AssetStatus.AVAILABLE

        assert _complete(conn, first).success             # la primera termina antes
        assert _status(conn, asset_id) is AssetStatus.IN_MAINTENANCE
        assert _complete(conn, second).success
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE
        # Una sola entrada y una sola salida, aunque hubo dos OT.
        assert _asset_actions(conn, asset_id) == ["MAINTENANCE_ENTER", "MAINTENANCE_EXIT"]

    def test_unstarted_order_does_not_keep_the_asset(self, conn):
        _, asset_id, tech = _setup(conn)
        started = _assigned_wo(conn, asset_id, tech)
        _assigned_wo(conn, asset_id, tech)                # asignada, nunca iniciada
        assert _step(conn, StartMaintenanceWorkOrderUseCase, started).success
        assert _complete(conn, started).success
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE

    def test_order_started_before_migration_500_does_not_block_the_return(self, conn):
        _, asset_id, tech = _setup(conn)
        legacy = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, legacy).success
        # Simula una OT iniciada antes de la 500: no guardó estado y el activo no cambió.
        conn.execute("UPDATE maintenance_work_orders SET asset_status_before_maintenance=NULL"
                     " WHERE id=?", (legacy,))
        conn.execute("UPDATE asset_registry SET status='AVAILABLE', version=version+1"
                     " WHERE id=?", (asset_id,))
        conn.commit()
        current = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, current).success
        assert _complete(conn, current).success
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE
        before = len(_asset_actions(conn, asset_id))
        assert _complete(conn, legacy).success             # no toca nada ni audita
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE
        assert len(_asset_actions(conn, asset_id)) == before


class TestCancel:
    def test_cancel_started_order_restores(self, conn):
        _, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
        assert _step(conn, PauseMaintenanceWorkOrderUseCase, wo_id).success
        r = _step(conn, CancelMaintenanceWorkOrderUseCase, wo_id, reason="Se compra nuevo")
        assert r.success, r.message
        assert _status(conn, asset_id) is AssetStatus.AVAILABLE
        assert _asset_actions(conn, asset_id) == ["MAINTENANCE_ENTER", "MAINTENANCE_EXIT"]

    def test_cancel_unstarted_order_touches_nothing(self, conn):
        _, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        version = SqliteAssetRepository(conn).get(asset_id).version
        assert _step(conn, CancelMaintenanceWorkOrderUseCase, wo_id, reason="Duplicada").success
        asset = SqliteAssetRepository(conn).get(asset_id)
        assert asset.status is AssetStatus.AVAILABLE and asset.version == version
        assert _asset_actions(conn, asset_id) == []

    def test_cancel_completed_order_does_not_restore_twice(self, conn):
        _, asset_id, tech = _setup(conn)
        first = _assigned_wo(conn, asset_id, tech)
        second = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, first).success
        assert _complete(conn, first).success
        assert _step(conn, StartMaintenanceWorkOrderUseCase, second).success
        # La primera ya no retiene al activo: cancelarla no lo saca de mantenimiento.
        assert _step(conn, CancelMaintenanceWorkOrderUseCase, first, reason="Error").success
        assert _status(conn, asset_id) is AssetStatus.IN_MAINTENANCE


class TestRejectedStart:
    def test_loaned_asset_cannot_start_maintenance(self, conn):
        b, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        loaned = build(conn, LoanAssetUseCase, employee_lookup=HrEmployeeLookup(conn)).execute(
            ctx(), asset_id, expected_return_at="2027-01-31",
            borrower_employee_id=employee(conn, b, name="Caro"))
        assert loaned.success, loaned.message
        r = _step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert not r.success
        assert "No se puede iniciar la orden OT-" in r.message
        assert "LOANED" in r.message and "devuelve primero el préstamo" in r.message
        assert _status(conn, asset_id) is AssetStatus.LOANED
        wo = SqliteMaintenanceWorkOrderRepository(conn).get(wo_id)
        assert wo.status.value == "ASSIGNED" and wo.asset_status_before_maintenance is None
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_order_executions"
                     " WHERE work_order_id=?", (wo_id,)) == 0

    def test_disposed_asset_cannot_start_maintenance(self, conn):
        _, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        conn.execute("UPDATE asset_registry SET status='DISPOSED', version=version+1"
                     " WHERE id=?", (asset_id,))
        conn.commit()
        r = _step(conn, StartMaintenanceWorkOrderUseCase, wo_id)
        assert not r.success and "DISPOSED" in r.message
        assert _status(conn, asset_id) is AssetStatus.DISPOSED
        assert SqliteMaintenanceWorkOrderRepository(conn).get(wo_id).status.value == "ASSIGNED"


class TestConcurrentChange:
    def test_status_changed_by_someone_else_is_not_overwritten(self, conn):
        _, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        assert _step(conn, StartMaintenanceWorkOrderUseCase, wo_id).success
        # Otro flujo (p. ej. una baja o un reporte de extravío) cambia el estado.
        conn.execute("UPDATE asset_registry SET status='MISSING', version=version+1"
                     " WHERE id=?", (asset_id,))
        conn.commit()
        assert _complete(conn, wo_id).success
        assert _status(conn, asset_id) is AssetStatus.MISSING
        assert _asset_actions(conn, asset_id) == ["MAINTENANCE_ENTER",
                                                  "MAINTENANCE_EXIT_SKIPPED"]
        assert len(_status_events(conn, asset_id)) == 1      # sólo la entrada


class TestMigration500:
    def test_column_is_idempotent_and_checked(self, conn):
        mod = importlib.import_module("migrations.standalone.500_assets_work_order_asset_hold")
        mod.run(conn)                                     # segunda corrida: no falla
        cols = {row[1] for row in conn.execute("PRAGMA table_info(maintenance_work_orders)")}
        assert "asset_status_before_maintenance" in cols
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE version='500'").fetchone()
        _, asset_id, tech = _setup(conn)
        wo_id = _assigned_wo(conn, asset_id, tech)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE maintenance_work_orders SET asset_status_before_maintenance="
                         "'NO_EXISTE' WHERE id=?", (wo_id,))
