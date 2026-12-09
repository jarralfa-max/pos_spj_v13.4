"""SDLC-ASSET-011 — casos de uso del registro de activos sobre SQLite real.

Cadena completa de migraciones (m000 + motor, incluida la 495). Cubre: los seis
casos de uso de §64, ``require()`` en backend (denegación sin permiso),
alcance de sucursal, idempotencia por ``operation_id`` (doble envío),
auditoría de §86 y outbox con sobre canónico entregado post-commit, más el
DEAD_LETTER del despachador y el catálogo único de eventos.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from backend.application.assets.authorization import AssetAuthorizationPolicy
from backend.application.assets.outbox_dispatcher import MAX_ATTEMPTS, drain_asset_outbox
from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import (
    AssetCommandContext,
    ChangeAssetConditionUseCase,
    CommissionAssetUseCase,
    CreateAssetUseCase,
    ReactivateAssetUseCase,
    SuspendAssetUseCase,
    UpdateAssetUseCase,
)
from backend.domain.assets.events import AssetEvents
from backend.infrastructure.db.repositories.assets import (
    AssetsUnitOfWork,
    SqliteAssetCategoryRepository,
    SqliteAssetRepository,
)
from backend.shared.events.application_bus import ApplicationEventBus
from backend.shared.events.event_names import EventName
from backend.shared.ids import new_uuid


@pytest.fixture(scope="module")
def _migrated():
    import migrations.m000_base_schema as base
    from migrations import engine as migrator

    conn = sqlite3.connect(":memory:")
    base.up(conn)
    conn.commit()
    migrator.up(conn)
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def conn(_migrated):
    mem = sqlite3.connect(":memory:")
    _migrated.backup(mem)
    mem.execute("PRAGMA foreign_keys=ON")
    yield mem
    mem.close()


class Checker:
    def __init__(self, granted=None):
        self.granted = set(granted) if granted is not None else None

    def has_permission(self, user_id, code):
        return self.granted is None or code in self.granted


class Scope:
    def __init__(self, branches=None):
        self.branches = branches

    def resolve(self, user_id, permission):
        if self.branches is None:
            return AssetDataScope(level=AssetScopeLevel.COMPANY)
        return AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=tuple(self.branches))


def _branch(conn) -> str:
    branch_id = new_uuid()
    conn.execute("INSERT INTO sucursales (id, nombre) VALUES (?, 'Sucursal')", (branch_id,))
    conn.commit()
    return branch_id


def _build(conn, cls, *, checker=None, scope=None, bus=None):
    bus = bus or ApplicationEventBus()
    return cls(lambda: AssetsUnitOfWork(conn), AssetAuthorizationPolicy(checker or Checker()),
               scope or Scope(), after_commit=lambda: drain_asset_outbox(conn, bus)), bus


def _ctx(user="u-1", op=None, **kw):
    return AssetCommandContext(user_id=user, operation_id=op or new_uuid(), **kw)


def _category_id(conn) -> str:
    return SqliteAssetCategoryRepository(conn).get_by_code("TECNOLOGIA").id


def _create(conn, branch_id, *, op=None, bus=None, **fields):
    use_case, bus = _build(conn, CreateAssetUseCase, bus=bus)
    result = use_case.execute(_ctx(op=op, branch_id=branch_id, workstation_id="CAJA-1"),
                              name="Báscula", asset_category_id=_category_id(conn),
                              branch_id=branch_id, **fields)
    return result, bus


def _count(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


class TestCreate:
    def test_create_persists_audits_and_publishes_canonical_envelope(self, conn):
        branch = _branch(conn)
        received = []
        bus = ApplicationEventBus()
        bus.subscribe(AssetEvents.ASSET_REGISTERED, received.append)
        result, _ = _create(conn, branch, bus=bus, serial_number="SN-1", criticality="HIGH")
        assert result.success, result.message
        asset = SqliteAssetRepository(conn).get(result.entity_id)
        assert asset.asset_number == result.data["asset_number"]
        assert asset.created_by_user_id == "u-1"
        audit = conn.execute(
            "SELECT action, user_id, operation_id, branch_id, workstation_id, after_json,"
            " before_json FROM asset_audit_log WHERE entity_id=?", (asset.id,)).fetchall()
        assert len(audit) == 1
        action, user, op, audit_branch, station, after, before = audit[0]
        assert (action, user, audit_branch, station) == ("CREATE", "u-1", branch, "CAJA-1")
        assert op == result.operation_id and before is None
        assert json.loads(after)["serial_number"] == "SN-1"
        # Post-commit: entregado y marcado.
        assert len(received) == 1
        envelope = received[0]
        for key in ("event_id", "operation_id", "entity_id", "occurred_at"):
            assert envelope[key]
        assert "timestamp" not in envelope
        assert envelope["entity_id"] == asset.id
        assert _count(conn, "SELECT COUNT(*) FROM asset_outbox WHERE status='DISPATCHED'") == 1

    def test_double_submit_creates_one_asset(self, conn):
        branch = _branch(conn)
        op = new_uuid()
        first, _ = _create(conn, branch, op=op)
        second, _ = _create(conn, branch, op=op)
        assert first.success and second.success
        assert second.data.get("replayed") is True
        assert second.entity_id == first.entity_id
        assert _count(conn, "SELECT COUNT(*) FROM asset_registry") == 1
        assert _count(conn, "SELECT COUNT(*) FROM asset_audit_log") == 1
        assert _count(conn, "SELECT COUNT(*) FROM asset_outbox") == 1

    def test_operation_id_of_another_operation_is_rejected(self, conn):
        branch = _branch(conn)
        created, _ = _create(conn, branch)
        use_case, _ = _build(conn, CommissionAssetUseCase)
        result = use_case.execute(_ctx(op=created.operation_id), created.entity_id)
        assert not result.success and result.error_code == "DUPLICATE_OPERATION"

    def test_denied_without_permission_writes_nothing(self, conn):
        branch = _branch(conn)
        use_case, _ = _build(conn, CreateAssetUseCase, checker=Checker(set()))
        result = use_case.execute(_ctx(), name="X", asset_category_id=_category_id(conn),
                                  branch_id=branch)
        assert not result.success and result.error_code == "PERMISSION_DENIED"
        assert _count(conn, "SELECT COUNT(*) FROM asset_registry") == 0
        assert _count(conn, "SELECT COUNT(*) FROM asset_processed_operations") == 0

    def test_denied_outside_branch_scope(self, conn):
        branch, other = _branch(conn), _branch(conn)
        use_case, _ = _build(conn, CreateAssetUseCase, scope=Scope([other]))
        result = use_case.execute(_ctx(), name="X", asset_category_id=_category_id(conn),
                                  branch_id=branch)
        assert result.error_code == "PERMISSION_DENIED"
        assert _count(conn, "SELECT COUNT(*) FROM asset_registry") == 0

    def test_no_scope_resolver_fails_closed(self, conn):
        branch = _branch(conn)
        use_case = CreateAssetUseCase(lambda: AssetsUnitOfWork(conn),
                                      AssetAuthorizationPolicy(Checker()), None)
        result = use_case.execute(_ctx(), name="X", asset_category_id=_category_id(conn),
                                  branch_id=branch)
        assert result.error_code == "PERMISSION_DENIED"


class TestLifecycle:
    def test_update_commission_suspend_reactivate_condition(self, conn):
        branch = _branch(conn)
        created, _ = _create(conn, branch)
        asset_id = created.entity_id

        update, _ = _build(conn, UpdateAssetUseCase)
        r = update.execute(_ctx(), asset_id, name="Báscula 30 kg", model="B30")
        assert r.success and set(r.data["changed_fields"]) == {"model", "name"}

        commission, _ = _build(conn, CommissionAssetUseCase)
        assert commission.execute(_ctx(), asset_id).data["status"] == "AVAILABLE"

        suspend, _ = _build(conn, SuspendAssetUseCase)
        assert suspend.execute(_ctx(), asset_id).error_code == "INVALID"   # sin motivo
        assert suspend.execute(_ctx(reason="Falla"), asset_id).data["status"] == "OUT_OF_SERVICE"

        reactivate, _ = _build(conn, ReactivateAssetUseCase)
        assert reactivate.execute(_ctx(), asset_id).data["status"] == "AVAILABLE"

        condition, _ = _build(conn, ChangeAssetConditionUseCase)
        assert condition.execute(_ctx(), asset_id, condition="DAMAGED").success

        asset = SqliteAssetRepository(conn).get(asset_id)
        assert asset.name == "Báscula 30 kg" and asset.condition.value == "DAMAGED"
        actions = [r[0] for r in conn.execute(
            "SELECT action FROM asset_audit_log WHERE entity_id=? ORDER BY rowid", (asset_id,))]
        assert actions == ["CREATE", "UPDATE", "COMMISSION", "SUSPEND", "REACTIVATE",
                           "CHANGE_CONDITION"]
        reason = conn.execute("SELECT reason FROM asset_audit_log WHERE action='SUSPEND'"
                              ).fetchone()[0]
        assert reason == "Falla"
        events = [r[0] for r in conn.execute("SELECT event_name FROM asset_outbox ORDER BY rowid")]
        assert events == [AssetEvents.ASSET_REGISTERED, AssetEvents.ASSET_UPDATED,
                          AssetEvents.ASSET_COMMISSIONED, AssetEvents.ASSET_STATUS_CHANGED,
                          AssetEvents.ASSET_STATUS_CHANGED, AssetEvents.ASSET_CONDITION_CHANGED]

    def test_sensitive_field_requires_sensitive_permission(self, conn):
        branch = _branch(conn)
        created, _ = _create(conn, branch)
        update, _ = _build(conn, UpdateAssetUseCase,
                           checker=Checker({AssetPermissions.EDIT}))
        result = update.execute(_ctx(), created.entity_id, serial_number="SN-9")
        assert result.error_code == "PERMISSION_DENIED"

    def test_stale_version_is_rejected(self, conn):
        branch = _branch(conn)
        created, _ = _create(conn, branch)
        update, _ = _build(conn, UpdateAssetUseCase)
        result = update.execute(_ctx(), created.entity_id, expected_version=99, name="Otra")
        assert result.error_code == "CONCURRENCY"

    def test_failed_mutation_rolls_back_audit_and_outbox(self, conn):
        branch = _branch(conn)
        created, _ = _create(conn, branch)
        reactivate, _ = _build(conn, ReactivateAssetUseCase)   # DRAFT no se reactiva
        assert reactivate.execute(_ctx(), created.entity_id).error_code == "INVALID"
        assert _count(conn, "SELECT COUNT(*) FROM asset_audit_log") == 1
        assert _count(conn, "SELECT COUNT(*) FROM asset_outbox") == 1


class TestOutbox:
    def test_failing_consumer_ends_in_dead_letter(self, conn):
        branch = _branch(conn)
        bus = ApplicationEventBus()

        def boom(_payload):
            raise RuntimeError("consumidor caído")

        bus.subscribe(AssetEvents.ASSET_REGISTERED, boom)
        result, _ = _create(conn, branch, bus=bus)
        assert result.success          # el commit no depende de la entrega
        assert conn.execute("SELECT status FROM asset_outbox").fetchone()[0] == "FAILED"
        for _ in range(MAX_ATTEMPTS):
            drain_asset_outbox(conn, bus)
        status, attempts, error = conn.execute(
            "SELECT status, attempt_count, last_error FROM asset_outbox").fetchone()
        assert status == "DEAD_LETTER" and attempts == MAX_ATTEMPTS
        assert "consumidor caído" in error


def test_single_event_catalog():
    for name in ("ASSET_CREATED", "MAINTENANCE_SCHEDULED", "MAINTENANCE_COMPLETED"):
        assert name not in EventName.__members__, name
