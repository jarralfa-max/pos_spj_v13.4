"""SDLC-ASSET-017 — generación automática de OT preventivas, medidores y avisos.

Sobre SQLite real (cadena completa de migraciones): el ciclo de fondo genera
una OT por vencimiento de calendario y otra por umbral de medidor, avanza el
plan en la misma transacción, es idempotente (correrlo dos veces no duplica),
la lectura de medidor nunca baja y los avisos de próximo/vencido llegan una
sola vez a quien puede asignar órdenes en esa sucursal.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.integrations.procurement_supplier_lookup import (
    ProcurementSupplierLookup,
)
from backend.application.assets.maintenance_scheduler import (
    NOTICE_DUE_SOON,
    NOTICE_OVERDUE,
    SYSTEM_USER,
    MaintenanceScheduler,
)
from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.scopes import NO_ASSET_SCOPE, AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import (
    ApproveMaintenanceWorkOrderUseCase,
    CreateMaintenancePlanUseCase,
    RecordMeterReadingUseCase,
    RegisterAssetMeterUseCase,
)
from backend.domain.assets.events import AssetEvents
from backend.infrastructure.db.repositories.assets import (
    SqliteAssetMeterRepository,
    SqliteMaintenancePlanRepository,
)
from backend.shared.ids import new_uuid
from tests.integration._assets_harness import (
    Checker,
    branch,
    build,
    copy_of,
    count,
    create_available_asset,
    ctx,
    migrated_connection,
)

TODAY = date(2026, 12, 8)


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


def _calendar_plan(conn, asset_id, due: str, frequency: str = "MONTHLY") -> str:
    r = _uc(conn, CreateMaintenancePlanUseCase).execute(
        ctx(user="u-plan"), asset_id, maintenance_type="PREVENTIVE", frequency_type=frequency,
        next_due_at=due, instructions="Limpieza")
    assert r.success, r.message
    return r.entity_id


def _meter(conn, asset_id, initial="1000") -> str:
    r = build(conn, RegisterAssetMeterUseCase).execute(
        ctx(), asset_id, meter_type="HOURS", unit_label="h", initial_reading=initial)
    assert r.success, r.message
    return r.entity_id


class _BranchScopes:
    """Alcance de asignar OT por usuario: {user_id: (sucursales,)}."""

    def __init__(self, mapping):
        self.mapping = mapping

    def resolve(self, user_id, permission):
        branches = self.mapping.get(user_id)
        if branches is None or permission != AssetPermissions.WORK_ORDER_ASSIGN:
            return NO_ASSET_SCOPE
        return AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=tuple(branches))


def _user(conn, branch_id) -> str:
    uid = new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES (?,?,?,?,?,?,1)", (uid, "Sup", f"s-{uid[-6:]}", "x",
                                                     "gerente", branch_id))
    conn.commit()
    return uid


def _cycle(conn, today=TODAY, scopes=None):
    return MaintenanceScheduler(conn, today=today,
                                scope_resolver=scopes or _BranchScopes({})).run_once()


class TestCalendarGeneration:
    def test_due_plan_generates_one_order_and_advances(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        plan_id = _calendar_plan(conn, asset_id, "2026-12-08")
        first = _cycle(conn)
        assert first.generated == 1 and first.failed == 0
        plan = SqliteMaintenancePlanRepository(conn).get(plan_id)
        assert plan.next_due_at == date(2027, 1, 8)
        row = conn.execute("SELECT created_by_user_id, plan_due_key, maintenance_type, status"
                           " FROM maintenance_work_orders").fetchone()
        assert row == (SYSTEM_USER, "2026-12-08", "PREVENTIVE", "REQUESTED")
        assert count(conn, "SELECT COUNT(*) FROM asset_outbox WHERE event_name=?",
                     (AssetEvents.MAINTENANCE_WORK_ORDER_CREATED,)) == 1

        again = _cycle(conn)
        assert again.generated == 0
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 1

    def test_overdue_periods_do_not_pile_up(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        plan_id = _calendar_plan(conn, asset_id, "2026-09-01")
        assert _cycle(conn).generated == 1
        assert SqliteMaintenancePlanRepository(conn).get(plan_id).next_due_at == date(2027, 1, 1)
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 1

    def test_interrupted_pass_does_not_duplicate(self, conn):
        """La OT del vencimiento ya existe (p. ej. generada a mano) pero el plan no
        avanzó: el ciclo sólo avanza el plan."""
        from backend.application.assets.use_cases import GenerateMaintenanceWorkOrderUseCase

        asset_id = create_available_asset(conn, branch(conn))
        plan_id = _calendar_plan(conn, asset_id, "2026-12-01")
        assert _uc(conn, GenerateMaintenanceWorkOrderUseCase).execute(ctx(), plan_id).success
        result = _cycle(conn)
        assert result.generated == 0 and result.advanced == 1
        assert count(conn, "SELECT COUNT(*) FROM maintenance_work_orders") == 1
        assert SqliteMaintenancePlanRepository(conn).get(plan_id).next_due_at == date(2027, 1, 1)

    def test_paused_or_future_plans_are_ignored(self, conn):
        from backend.application.assets.use_cases import UpdateMaintenancePlanUseCase

        asset_id = create_available_asset(conn, branch(conn))
        _calendar_plan(conn, asset_id, "2027-02-01")
        paused = _calendar_plan(conn, asset_id, "2026-11-01")
        assert _uc(conn, UpdateMaintenancePlanUseCase).execute(ctx(), paused,
                                                               status="PAUSED").success
        assert _cycle(conn).generated == 0

    def test_system_actor_cannot_approve_its_order(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        _calendar_plan(conn, asset_id, "2026-12-08")
        _cycle(conn)
        wo_id = conn.execute("SELECT id FROM maintenance_work_orders").fetchone()[0]
        r = _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(ctx(user=SYSTEM_USER), wo_id)
        assert not r.success
        assert _uc(conn, ApproveMaintenanceWorkOrderUseCase).execute(
            ctx(user="u-boss"), wo_id).success


class TestMeters:
    def test_reading_never_goes_down_and_is_recorded(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        meter_id = _meter(conn, asset_id)
        rec = build(conn, RecordMeterReadingUseCase)
        assert rec.execute(ctx(), meter_id, reading="1200.5").success
        lower = rec.execute(ctx(), meter_id, reading="1100")
        assert not lower.success
        assert not rec.execute(ctx(), meter_id, reading=1300.0).success   # float
        assert SqliteAssetMeterRepository(conn).get(meter_id).current_reading == Decimal("1200.5")
        assert count(conn, "SELECT COUNT(*) FROM asset_meter_readings") == 1
        assert count(conn, "SELECT COUNT(*) FROM asset_outbox WHERE event_name=?",
                     (AssetEvents.ASSET_METER_READING_RECORDED,)) == 1

    def test_reading_needs_permission(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        meter_id = _meter(conn, asset_id)
        r = build(conn, RecordMeterReadingUseCase,
                  checker=Checker({AssetPermissions.VIEW})).execute(ctx(), meter_id, reading="5")
        assert not r.success and r.error_code == "PERMISSION_DENIED"

    def test_meter_threshold_generates_order(self, conn):
        asset_id = create_available_asset(conn, branch(conn))
        meter_id = _meter(conn, asset_id, initial="1000")
        r = _uc(conn, CreateMaintenancePlanUseCase).execute(
            ctx(user="u-plan"), asset_id, maintenance_type="PREVENTIVE",
            frequency_type="METER_BASED", meter_id=meter_id, meter_interval="250")
        assert r.success, r.message
        plan_id = r.entity_id
        assert SqliteMaintenancePlanRepository(conn).get(plan_id).meter_next_due == Decimal("1250")
        assert _cycle(conn).generated == 0
        assert build(conn, RecordMeterReadingUseCase).execute(ctx(), meter_id,
                                                              reading="1260").success
        assert _cycle(conn).generated == 1
        assert _cycle(conn).generated == 0
        assert conn.execute("SELECT plan_due_key FROM maintenance_work_orders").fetchone()[0] \
            == "METER:1250"
        assert SqliteMaintenancePlanRepository(conn).get(plan_id).meter_next_due == Decimal("1500")

    def test_meter_plan_requires_meter_of_the_asset(self, conn):
        b = branch(conn)
        asset_id, other = create_available_asset(conn, b), create_available_asset(conn, b)
        foreign = _meter(conn, other)
        r = _uc(conn, CreateMaintenancePlanUseCase).execute(
            ctx(), asset_id, maintenance_type="PREVENTIVE", frequency_type="METER_BASED",
            meter_id=foreign, meter_interval="10")
        assert not r.success


class TestNotices:
    def test_due_soon_and_overdue_notices_reach_branch_supervisors_once(self, conn):
        b, far = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, b)
        mine, other = _user(conn, b), _user(conn, far)
        scopes = _BranchScopes({mine: (b,), other: (far,)})
        _calendar_plan(conn, asset_id, "2026-12-12")       # próximo (≤ 7 días)
        _calendar_plan(conn, asset_id, "2026-12-01")       # vencido → OT sin empezar
        _cycle(conn, scopes=scopes)
        _cycle(conn, scopes=scopes)
        rows = conn.execute("SELECT empleado_id, tipo FROM notification_inbox"
                            " ORDER BY tipo").fetchall()
        assert rows == [(mine, NOTICE_DUE_SOON), (mine, NOTICE_OVERDUE)]
