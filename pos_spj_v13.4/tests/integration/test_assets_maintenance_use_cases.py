"""SDLC-ASSET-016 — planes y órdenes de trabajo de mantenimiento sobre SQLite real.

Ciclo completo de una OT (crear → aprobar → asignar → iniciar → pausar →
reanudar → completar → cerrar) con folio por sucursal, tareas, tramos de
trabajo y recursos; prioridad ≥ criticidad; técnico por RRHH y proveedor por
el maestro de Compras; costo en Decimal con permiso propio; segregación de
funciones, alcance, denegación sin permiso, doble envío y una sola OT por
plan y vencimiento.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.integrations.procurement_supplier_lookup import (
    ProcurementSupplierLookup,
)
from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.asset_read_services import (
    MaintenanceWorkOrderQueryService,
)
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import (
    AddWorkOrderTaskUseCase,
    ApproveMaintenanceWorkOrderUseCase,
    AssignMaintenanceWorkOrderUseCase,
    CancelMaintenanceWorkOrderUseCase,
    CloseMaintenanceWorkOrderUseCase,
    CompleteMaintenanceWorkOrderUseCase,
    CompleteWorkOrderTaskUseCase,
    CreateCorrectiveWorkOrderUseCase,
    CreateMaintenancePlanUseCase,
    GenerateMaintenanceWorkOrderUseCase,
    PauseMaintenanceWorkOrderUseCase,
    RecordWorkOrderResourceUseCase,
    StartMaintenanceWorkOrderUseCase,
    UpdateMaintenancePlanUseCase,
)
from backend.domain.assets.events import AssetEvents
from backend.infrastructure.db.repositories.assets import (
    SqliteAssetRepository,
    SqliteMaintenancePlanRepository,
    SqliteMaintenanceWorkOrderRepository,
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

ALL_BUT_COST = {p for p in vars(AssetPermissions).values()
                if isinstance(p, str) and p.startswith("ACTIVOS.")} - {
    AssetPermissions.MAINTENANCE_COST_EDIT}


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


def _uc(conn, cls, **kw):
    return build(conn, cls, employee_lookup=HrEmployeeLookup(conn),
                 supplier_lookup=ProcurementSupplierLookup(conn), **kw)


def _coded_branch(conn, code: str = "QRO") -> str:
    branch_id = branch(conn)
    conn.execute("INSERT INTO branch_profiles (id, branch_id, code, name, created_at,"
                 " updated_at) VALUES (?,?,?,?,'x','x')", (new_uuid(), branch_id, code, "S"))
    conn.commit()
    return branch_id


def _supplier(conn, *, status: str = "ACTIVE") -> str:
    supplier_id = new_uuid()
    conn.execute("INSERT INTO supplier_master (id, supplier_code, legal_name, status,"
                 " created_at, updated_at) VALUES (?,?,?,?,'x','x')",
                 (supplier_id, f"P-{supplier_id[-6:]}", "Taller Frío", status))
    conn.commit()
    return supplier_id


def _corrective(conn, asset_id, *, user="u-req", checker=None, scope=None, **kw):
    return _uc(conn, CreateCorrectiveWorkOrderUseCase, checker=checker, scope=scope).execute(
        ctx(user=user), asset_id, reported_issue="No enfría", **kw)


def _approved_assigned(conn, asset_id, technician):
    wo_id = _corrective(conn, asset_id).entity_id
    assert _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user="u-boss"), wo_id).success
    assigned = _uc(conn, AssignMaintenanceWorkOrderUseCase).execute(
        ctx(user="u-boss"), wo_id, employee_id=technician)
    assert assigned.success, assigned.message
    return wo_id


class TestWorkOrderCycle:
    def test_full_cycle_with_folio_tasks_executions_and_cost(self, conn):
        b = _coded_branch(conn)
        asset_id = create_available_asset(conn, b)
        tech = employee(conn, b)
        created = _corrective(conn, asset_id, tasks=["Revisar compresor"])
        assert created.success, created.message
        wo_id = created.entity_id
        wo = SqliteMaintenanceWorkOrderRepository(conn).get(wo_id)
        assert wo.work_order_number == "OT-QRO-000001"
        assert wo.status.value == "REQUESTED" and wo.branch_id == b

        steps = [
            (ApproveMaintenanceWorkOrderUseCase, {}),
            (AssignMaintenanceWorkOrderUseCase, {"employee_id": tech}),
            (StartMaintenanceWorkOrderUseCase, {}),
            (PauseMaintenanceWorkOrderUseCase, {"waiting_for": "PARTS"}),
            (StartMaintenanceWorkOrderUseCase, {}),
        ]
        for cls, kwargs in steps:
            r = _uc(conn, cls).execute(ctx(user="u-boss"), wo_id, **kwargs)
            assert r.success, (cls.__name__, r.message)

        task_id = conn.execute("SELECT id FROM maintenance_work_order_tasks"
                               " WHERE work_order_id=?", (wo_id,)).fetchone()[0]
        blocked = _uc(conn, CompleteMaintenanceWorkOrderUseCase).execute(
            ctx(user="u-tech"), wo_id, resolution="Cambio de relevador")
        assert not blocked.success and "pendiente" in blocked.message
        assert _uc(conn, CompleteWorkOrderTaskUseCase).execute(ctx(user="u-tech"), task_id).success
        resource = _uc(conn, RecordWorkOrderResourceUseCase).execute(
            ctx(user="u-tech"), wo_id, resource_type="LABOR", description="Técnico",
            quantity="1.5", unit_cost="200.00", employee_id=tech)
        assert resource.success, resource.message

        done = _uc(conn, CompleteMaintenanceWorkOrderUseCase).execute(
            ctx(user="u-tech"), wo_id, resolution="Cambio de relevador", downtime_minutes=90)
        assert done.success, done.message
        wo = SqliteMaintenanceWorkOrderRepository(conn).get(wo_id)
        assert wo.actual_cost.amount == Decimal("300.00")
        assert conn.execute("SELECT actual_cost FROM maintenance_work_orders WHERE id=?",
                            (wo_id,)).fetchone()[0] == "300.00"
        assert _uc(conn, CloseMaintenanceWorkOrderUseCase).execute(ctx(user="u-boss"), wo_id).success

        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_order_executions"
                           " WHERE work_order_id=? AND ended_at IS NOT NULL", (wo_id,)) == 2
        events = {row[0] for row in conn.execute("SELECT event_name FROM asset_outbox")}
        assert {AssetEvents.MAINTENANCE_WORK_ORDER_CREATED,
                AssetEvents.MAINTENANCE_WORK_ORDER_APPROVED,
                AssetEvents.MAINTENANCE_WORK_ORDER_ASSIGNED, AssetEvents.MAINTENANCE_STARTED,
                AssetEvents.MAINTENANCE_PAUSED, AssetEvents.MAINTENANCE_RESUMED,
                AssetEvents.MAINTENANCE_COMPLETED, AssetEvents.MAINTENANCE_CLOSED} <= events
        # El costo es evidencia: Activos no confirma costo a Finanzas (SDLC-ASSET-019).
        assert AssetEvents.MAINTENANCE_COST_CONFIRMED not in events

    def test_folio_is_per_branch_series(self, conn):
        b1, b2 = _coded_branch(conn, "QRO"), _coded_branch(conn, "MTY")
        a1, a2 = create_available_asset(conn, b1), create_available_asset(conn, b2)
        repo = SqliteMaintenanceWorkOrderRepository(conn)
        numbers = [repo.get(_corrective(conn, a).entity_id).work_order_number
                   for a in (a1, a1, a2)]
        assert numbers == ["OT-QRO-000001", "OT-QRO-000002", "OT-MTY-000001"]

    def test_priority_never_below_asset_criticality(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        conn.execute("UPDATE asset_registry SET criticality='HIGH' WHERE id=?", (asset_id,))
        conn.commit()
        wo_id = _corrective(conn, asset_id, priority="LOW").entity_id
        assert SqliteMaintenanceWorkOrderRepository(conn).get(wo_id).priority.value == "HIGH"
        wo_id = _corrective(conn, asset_id, priority="CRITICAL").entity_id
        assert SqliteMaintenanceWorkOrderRepository(conn).get(wo_id).priority.value == "CRITICAL"

    def test_requester_cannot_approve(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        wo_id = _corrective(conn, asset_id).entity_id
        r = _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user="u-req"), wo_id)
        assert not r.success and r.error_code == "SEGREGATION_OF_DUTIES"

    def test_cancel_requires_reason(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        wo_id = _corrective(conn, asset_id).entity_id
        uc = _uc(conn, CancelMaintenanceWorkOrderUseCase)
        assert not uc.execute(ctx(user="u-boss"), wo_id).success
        assert uc.execute(ctx(user="u-boss", reason="Duplicada"), wo_id).success
        added = _uc(conn, AddWorkOrderTaskUseCase).execute(ctx(), wo_id, description="x")
        assert not added.success


class TestReferences:
    def test_inactive_technician_is_rejected(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        wo_id = _corrective(conn, asset_id).entity_id
        assert _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user="u-boss"), wo_id).success
        r = _uc(conn, AssignMaintenanceWorkOrderUseCase).execute(
            ctx(user="u-boss"), wo_id, employee_id=employee(conn, b, active=False))
        assert not r.success and "RRHH" in r.message

    def test_external_supplier_comes_from_procurement(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        wo_id = _corrective(conn, asset_id).entity_id
        assert _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user="u-boss"), wo_id).success
        assign = _uc(conn, AssignMaintenanceWorkOrderUseCase)
        assert not assign.execute(ctx(user="u-boss"), wo_id, supplier_id=new_uuid()).success
        blocked = _supplier(conn, status="SUSPENDED")
        assert not assign.execute(ctx(user="u-boss"), wo_id, supplier_id=blocked).success
        r = assign.execute(ctx(user="u-boss"), wo_id, supplier_id=_supplier(conn))
        assert r.success, r.message
        wo = SqliteMaintenanceWorkOrderRepository(conn).get(wo_id)
        assert wo.provider_type.value == "EXTERNAL" and wo.status.value == "ASSIGNED"


class TestPermissionsAndIntegrity:
    def test_cost_needs_cost_permission(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        r = _corrective(conn, asset_id, estimated_cost="1500.00",
                        checker=Checker(ALL_BUT_COST))
        assert not r.success and r.error_code == "PERMISSION_DENIED"
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 0
        ok = _corrective(conn, asset_id, estimated_cost="1500.00")
        assert ok.success
        assert conn.execute("SELECT estimated_cost FROM maintenance_work_orders").fetchone()[0] \
            == "1500.00"

    def test_float_cost_is_rejected(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        r = _corrective(conn, asset_id, estimated_cost=12.5)
        assert not r.success

    def test_denied_without_permission_and_out_of_scope(self, conn):
        b, other = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, b)
        denied = _corrective(conn, asset_id, checker=Checker({AssetPermissions.VIEW}))
        assert not denied.success and denied.error_code == "PERMISSION_DENIED"
        far = _corrective(conn, asset_id, scope=Scope([other]))
        assert not far.success and far.error_code == "PERMISSION_DENIED"
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 0

    def test_double_submit_is_idempotent(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        uc = _uc(conn, CreateCorrectiveWorkOrderUseCase)
        op = ctx(user="u-req")
        first = uc.execute(op, asset_id, reported_issue="Ruido")
        again = uc.execute(op, asset_id, reported_issue="Ruido")
        assert first.success and again.entity_id == first.entity_id
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 1

    def test_stale_version_cannot_overwrite(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        wo_id = _corrective(conn, asset_id).entity_id
        stale = SqliteMaintenanceWorkOrderRepository(conn)
        wo = stale.get(wo_id)
        assert _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user="u-boss"), wo_id).success
        wo.cancel("tarde")
        from backend.domain.assets.exceptions import AssetConcurrencyError
        with pytest.raises(AssetConcurrencyError):
            stale.update(wo)


class TestPlans:
    def _plan(self, conn, asset_id, **kw):
        return _uc(conn, CreateMaintenancePlanUseCase).execute(
            ctx(user="u-plan"), asset_id, maintenance_type="PREVENTIVE",
            frequency_type="MONTHLY", next_due_at="2026-12-15",
            instructions="Limpiar condensador\nRevisar gas", **kw)

    def test_plan_generates_one_work_order_per_due_date(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        plan = self._plan(conn, asset_id, estimated_cost="800")
        assert plan.success, plan.message
        gen = _uc(conn, GenerateMaintenanceWorkOrderUseCase)
        first = gen.execute(ctx(user="u-plan"), plan.entity_id)
        again = gen.execute(ctx(user="u-plan"), plan.entity_id)
        assert first.success and again.success and again.entity_id == first.entity_id
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 1
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_order_tasks") == 2
        wo = SqliteMaintenanceWorkOrderRepository(conn).get(first.entity_id)
        assert wo.maintenance_type.value == "PREVENTIVE" and wo.plan_due_key == "2026-12-15"
        assert wo.estimated_cost.amount == Decimal("800.00")

    def test_update_and_pause_plan(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        plan_id = self._plan(conn, asset_id).entity_id
        upd = _uc(conn, UpdateMaintenancePlanUseCase)
        r = upd.execute(ctx(), plan_id, expected_version=1, frequency_type="QUARTERLY")
        assert r.success, r.message
        stale = upd.execute(ctx(), plan_id, expected_version=1, instructions="x")
        assert not stale.success and stale.error_code == "CONCURRENCY"
        assert upd.execute(ctx(), plan_id, status="PAUSED").success
        plan = SqliteMaintenancePlanRepository(conn).get(plan_id)
        assert plan.frequency_type.value == "QUARTERLY" and plan.status.value == "PAUSED"
        r = _uc(conn, GenerateMaintenanceWorkOrderUseCase).execute(ctx(), plan_id)
        assert not r.success

    def test_preventive_corrective_is_rejected(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        r = _corrective(conn, asset_id, maintenance_type="PREVENTIVE")
        assert not r.success


class TestQuery:
    def test_board_lists_open_orders_in_scope(self, conn):
        b, other = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, b)
        _corrective(conn, asset_id)
        service = MaintenanceWorkOrderQueryService(SqliteMaintenanceWorkOrderRepository(conn),
                                                   assets=SqliteAssetRepository(conn))
        mine = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=(b,))
        far = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=(other,))
        assert len(service.list_all_open(scope=mine)) == 1
        assert service.list_all_open(scope=far) == []
