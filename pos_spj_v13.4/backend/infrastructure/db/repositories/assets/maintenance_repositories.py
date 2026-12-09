"""Planes y órdenes de trabajo de mantenimiento (SDLC-ASSET-016, migración 498).

Implementa ``MaintenancePlanRepositoryPort`` y ``MaintenanceWorkOrderRepositoryPort``
más tareas, tramos de trabajo y recursos de la orden. Costos como texto
Decimal (``Money``), nunca REAL. ``update`` sólo escribe si la fila conserva la
versión con que se leyó (dos personas no avanzan la misma orden dos veces).
El folio ``OT-<sucursal>-000001`` sale del contador seguro de documentos con su
propio espacio de nombres; se reserva dentro de la transacción del llamador.
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

from backend.domain.assets.entities.maintenance_execution import (
    MaintenanceExecution,
    MaintenanceResource,
    MaintenanceResourceType,
    MaintenanceTask,
    MaintenanceTaskStatus,
)
from backend.domain.assets.entities.maintenance_plan import MaintenancePlan
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import (
    AssetCriticality,
    AssetStatus,
    MaintenanceFrequencyType,
    MaintenancePlanStatus,
    MaintenanceProviderType,
    MaintenanceType,
    MaintenanceWorkOrderStatus,
)
from backend.domain.assets.exceptions import (
    AssetConcurrencyError,
    MaintenancePlanNotFoundError,
    MaintenanceStateInvalidError,
    MaintenanceWorkOrderNotFoundError,
)
from backend.domain.document_output.entities.document_number_sequence import (
    DocumentNumberSequence,
)
from backend.domain.finance.value_objects.money import Money
from backend.infrastructure.db.repositories.assets.base import (
    AssetsRepositoryBase,
    from_iso,
    to_iso,
)
from backend.infrastructure.db.repositories.document_output.branch_document_folio import (
    branch_folio_prefix,
)
from backend.infrastructure.db.repositories.document_output.document_number_sequence_repository import (  # noqa: E501
    SqliteDocumentNumberSequenceRepository,
)

#: Estados en los que la orden sigue abierta.
OPEN_WORK_ORDER_STATUSES = tuple(
    s.value for s in MaintenanceWorkOrderStatus
    if s not in (MaintenanceWorkOrderStatus.CLOSED, MaintenanceWorkOrderStatus.CANCELLED,
                 MaintenanceWorkOrderStatus.COMPLETED))

#: Prefijo de la serie de folios de OT en ``document_number_sequences``.
WORK_ORDER_SEQUENCE_NAMESPACE = "ACTIVOS:OT:"
WORK_ORDER_PREFIX = "OT"
WORK_ORDER_DIGITS = 6


def _money_text(value: Money | None) -> str | None:
    return None if value is None else str(value.amount)


def _money(value: str | None, currency: str | None) -> Money | None:
    if value in (None, ""):
        return None
    return Money(Decimal(value), currency or "MXN")


def _currency(*values: Money | None) -> str:
    for value in values:
        if value is not None:
            return value.currency_code
    return "MXN"


class _VersionedRepository(AssetsRepositoryBase):
    _table = ""
    _what = ""

    def __init__(self, connection) -> None:
        super().__init__(connection)
        self._loaded_version: dict[str, int] = {}

    def _remember(self, entity) -> None:
        self._loaded_version[entity.id] = entity.version

    def _guarded_update(self, entity, columns: tuple[str, ...], row: dict,
                        not_found: type[Exception]) -> None:
        expected = self._loaded_version.get(entity.id)
        if expected is None:
            raise AssetConcurrencyError(f"{self._what} no se leyó antes de actualizarla")
        cursor = self._execute(
            f"UPDATE {self._table} SET {', '.join(f'{c}=?' for c in columns)}"
            " WHERE id=? AND version=?",
            tuple(row[c] for c in columns) + (entity.id, expected))
        if cursor.rowcount == 0:
            exists = self._query_one(f"SELECT 1 AS x FROM {self._table} WHERE id=?",
                                     (entity.id,))
            if exists is None:
                raise not_found(f"No existe {self._what.lower()} {entity.id}")
            raise AssetConcurrencyError(f"{self._what} cambió desde que se leyó; recárgala")
        self._remember(entity)


# ── planes ───────────────────────────────────────────────────────────────────
_PLAN_COLS = ("id", "asset_id", "maintenance_type", "frequency_type", "frequency_value",
              "meter_trigger", "next_due_at", "priority", "estimated_duration_minutes",
              "estimated_cost", "currency_code", "assigned_team", "external_provider_id",
              "instructions", "status", "operation_id", "created_by_user_id", "version",
              "created_at", "updated_at",
              # SDLC-ASSET-017 (migración 499): disparo estructurado por medidor.
              "meter_id", "meter_interval", "meter_next_due")
_PLAN_MUTABLE = tuple(c for c in _PLAN_COLS
                      if c not in ("id", "asset_id", "operation_id", "created_by_user_id",
                                   "created_at"))


def _plan_row(plan: MaintenancePlan) -> dict:
    return {
        "id": plan.id, "asset_id": plan.asset_id,
        "maintenance_type": plan.maintenance_type.value,
        "frequency_type": plan.frequency_type.value, "frequency_value": plan.frequency_value,
        "meter_trigger": plan.meter_trigger, "next_due_at": to_iso(plan.next_due_at),
        "priority": plan.priority.value,
        "estimated_duration_minutes": plan.estimated_duration_minutes,
        "estimated_cost": _money_text(plan.estimated_cost),
        "currency_code": _currency(plan.estimated_cost),
        "assigned_team": plan.assigned_team, "external_provider_id": plan.external_provider_id,
        "instructions": plan.instructions or "", "status": plan.status.value,
        "operation_id": plan.operation_id, "created_by_user_id": plan.created_by_user_id,
        "version": plan.version, "created_at": plan.created_at, "updated_at": plan.updated_at,
        "meter_id": plan.meter_id, "meter_interval": _decimal_text(plan.meter_interval),
        "meter_next_due": _decimal_text(plan.meter_next_due),
    }


def _decimal_text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _decimal(value: str | None) -> Decimal | None:
    return None if value in (None, "") else Decimal(value)


def _plan(row: dict) -> MaintenancePlan:
    data = dict(row)
    currency = data.pop("currency_code")
    data["maintenance_type"] = MaintenanceType(data["maintenance_type"])
    data["frequency_type"] = MaintenanceFrequencyType(data["frequency_type"])
    data["priority"] = AssetCriticality(data["priority"])
    data["status"] = MaintenancePlanStatus(data["status"])
    data["next_due_at"] = from_iso(data["next_due_at"])
    data["estimated_cost"] = _money(data["estimated_cost"], currency)
    data["meter_interval"] = _decimal(data["meter_interval"])
    data["meter_next_due"] = _decimal(data["meter_next_due"])
    return MaintenancePlan(**data)


class SqliteMaintenancePlanRepository(_VersionedRepository):
    _table = "maintenance_plans"
    _what = "El plan de mantenimiento"

    def _many(self, where: str = "", params: tuple = ()) -> list[MaintenancePlan]:
        rows = self._query(f"SELECT {', '.join(_PLAN_COLS)} FROM maintenance_plans {where}"
                           " ORDER BY next_due_at IS NULL, next_due_at, created_at", params)
        plans = [_plan(r) for r in rows]
        for plan in plans:
            self._remember(plan)
        return plans

    def save(self, plan: MaintenancePlan) -> None:
        row = _plan_row(plan)
        self._insert(f"INSERT INTO maintenance_plans ({', '.join(_PLAN_COLS)})"
                     f" VALUES ({', '.join('?' for _ in _PLAN_COLS)})",
                     tuple(row[c] for c in _PLAN_COLS), MaintenanceStateInvalidError,
                     "Plan de mantenimiento")
        self._remember(plan)

    def update(self, plan: MaintenancePlan) -> None:
        self._guarded_update(plan, _PLAN_MUTABLE, _plan_row(plan),
                             MaintenancePlanNotFoundError)

    def get(self, plan_id: str) -> MaintenancePlan | None:
        found = self._many("WHERE id=?", (plan_id,))
        return found[0] if found else None

    def list_active(self) -> list[MaintenancePlan]:
        return self._many("WHERE status='ACTIVE'")

    def list_due(self, *, as_of: str) -> list[MaintenancePlan]:
        return self._many("WHERE status='ACTIVE' AND next_due_at IS NOT NULL"
                          " AND next_due_at <= ?", (as_of,))

    def list_for_asset(self, asset_id: str) -> list[MaintenancePlan]:
        return self._many("WHERE asset_id=?", (asset_id,))

    def list_all(self) -> list[MaintenancePlan]:
        return self._many()


# ── órdenes de trabajo ───────────────────────────────────────────────────────
_WO_COLS = ("id", "work_order_number", "asset_id", "branch_id", "maintenance_plan_id",
            "plan_due_key", "maintenance_type", "priority", "status", "description",
            "reported_issue", "provider_type", "scheduled_at", "started_at", "completed_at",
            "assigned_employee_id", "external_supplier_id", "estimated_cost", "actual_cost",
            "currency_code", "downtime_minutes", "resolution", "root_cause",
            "created_by_user_id", "approved_by_user_id", "operation_id", "version",
            "created_at", "updated_at",
            # Migración 500 (decisión 2026-12-08): estado del activo antes de la OT.
            "asset_status_before_maintenance")
_WO_MUTABLE = tuple(c for c in _WO_COLS
                    if c not in ("id", "work_order_number", "asset_id", "branch_id",
                                 "maintenance_plan_id", "plan_due_key", "operation_id",
                                 "created_by_user_id", "created_at"))


def _wo_row(wo: MaintenanceWorkOrder) -> dict:
    data = {c: getattr(wo, c) for c in _WO_COLS if c != "currency_code"}
    data["maintenance_type"] = wo.maintenance_type.value
    data["priority"] = wo.priority.value
    data["status"] = wo.status.value
    data["provider_type"] = wo.provider_type.value
    data["estimated_cost"] = _money_text(wo.estimated_cost)
    data["actual_cost"] = _money_text(wo.actual_cost)
    data["currency_code"] = _currency(wo.actual_cost, wo.estimated_cost)
    data["resolution"] = wo.resolution or ""
    data["root_cause"] = wo.root_cause or ""
    data["description"] = wo.description or ""
    data["reported_issue"] = wo.reported_issue or ""
    data["asset_status_before_maintenance"] = (
        None if wo.asset_status_before_maintenance is None
        else wo.asset_status_before_maintenance.value)
    return data


def _wo(row: dict) -> MaintenanceWorkOrder:
    data = dict(row)
    currency = data.pop("currency_code")
    data["maintenance_type"] = MaintenanceType(data["maintenance_type"])
    data["priority"] = AssetCriticality(data["priority"])
    data["status"] = MaintenanceWorkOrderStatus(data["status"])
    data["provider_type"] = MaintenanceProviderType(data["provider_type"])
    data["estimated_cost"] = _money(data["estimated_cost"], currency)
    data["actual_cost"] = _money(data["actual_cost"], currency)
    if data["asset_status_before_maintenance"] is not None:
        data["asset_status_before_maintenance"] = AssetStatus(
            data["asset_status_before_maintenance"])
    return MaintenanceWorkOrder(**data)


class SqliteMaintenanceWorkOrderRepository(_VersionedRepository):
    _table = "maintenance_work_orders"
    _what = "La orden de trabajo"

    def _many(self, where: str = "", params: tuple = (), *,
              limit: int | None = None) -> list[MaintenanceWorkOrder]:
        tail = f" LIMIT {int(limit)}" if limit else ""
        rows = self._query(
            f"SELECT {', '.join(_WO_COLS)} FROM maintenance_work_orders {where}"
            f" ORDER BY scheduled_at IS NULL, scheduled_at, created_at DESC{tail}", params)
        orders = [_wo(r) for r in rows]
        for wo in orders:
            self._remember(wo)
        return orders

    def save(self, wo: MaintenanceWorkOrder) -> None:
        row = _wo_row(wo)
        self._insert(f"INSERT INTO maintenance_work_orders ({', '.join(_WO_COLS)})"
                     f" VALUES ({', '.join('?' for _ in _WO_COLS)})",
                     tuple(row[c] for c in _WO_COLS), MaintenanceStateInvalidError,
                     "Orden de trabajo")
        self._remember(wo)

    def update(self, wo: MaintenanceWorkOrder) -> None:
        self._guarded_update(wo, _WO_MUTABLE, _wo_row(wo), MaintenanceWorkOrderNotFoundError)

    def get(self, work_order_id: str) -> MaintenanceWorkOrder | None:
        found = self._many("WHERE id=?", (work_order_id,))
        return found[0] if found else None

    def get_by_work_order_number(self, work_order_number: str) -> MaintenanceWorkOrder | None:
        found = self._many("WHERE work_order_number=?", (work_order_number,))
        return found[0] if found else None

    def find_by_operation_id(self, operation_id: str) -> MaintenanceWorkOrder | None:
        found = self._many("WHERE operation_id=?", (operation_id,))
        return found[0] if found else None

    def find_for_plan_due(self, plan_id: str, due_key: str) -> MaintenanceWorkOrder | None:
        found = self._many("WHERE maintenance_plan_id=? AND plan_due_key=?",
                           (plan_id, due_key))
        return found[0] if found else None

    def list_open_for_asset(self, asset_id: str) -> list[MaintenanceWorkOrder]:
        marks = ",".join("?" for _ in OPEN_WORK_ORDER_STATUSES)
        return self._many(f"WHERE asset_id=? AND status IN ({marks})",
                          (asset_id, *OPEN_WORK_ORDER_STATUSES))

    def list_by_status(self, status: str) -> list[MaintenanceWorkOrder]:
        return self._many("WHERE status=?", (status,))

    def list_all_open(self, *, branch_id: str | None = None) -> list[MaintenanceWorkOrder]:
        marks = ",".join("?" for _ in OPEN_WORK_ORDER_STATUSES)
        if branch_id:
            return self._many(f"WHERE branch_id=? AND status IN ({marks})",
                              (branch_id, *OPEN_WORK_ORDER_STATUSES))
        return self._many(f"WHERE status IN ({marks})", OPEN_WORK_ORDER_STATUSES)

    def list_recent(self, *, limit: int = 300) -> list[MaintenanceWorkOrder]:
        return self._many(limit=limit)


class WorkOrderNumberGenerator:
    """Folio ``OT-<código sucursal>-000001``; nunca ``MAX()+1``."""

    def __init__(self, connection) -> None:
        self._conn = connection
        self._sequences = SqliteDocumentNumberSequenceRepository(connection)

    def next_number(self, branch_id: str | None) -> str:
        series = (branch_folio_prefix(self._conn, WORK_ORDER_PREFIX, branch_id)
                  if branch_id else WORK_ORDER_PREFIX)
        key = f"{WORK_ORDER_SEQUENCE_NAMESPACE}{series}"
        sequence = self._sequences.get_by_prefix(key)
        if sequence is None:
            sequence = DocumentNumberSequence.create(prefix=key)
            try:
                self._sequences.save(sequence)
            except sqlite3.IntegrityError:
                sequence = self._sequences.get_by_prefix(key)
        number = self._sequences.reserve_and_get(sequence.id, period_key="")
        return f"{series}-{number:0{WORK_ORDER_DIGITS}d}"


# ── ejecución: tareas, tramos y recursos ─────────────────────────────────────
_TASK_COLS = ("id", "work_order_id", "sequence", "description", "status", "completed_by",
              "completed_at", "notes")


class SqliteMaintenanceTaskRepository(AssetsRepositoryBase):
    def save(self, task: MaintenanceTask) -> None:
        self._insert(f"INSERT INTO maintenance_work_order_tasks ({', '.join(_TASK_COLS)})"
                     f" VALUES ({', '.join('?' for _ in _TASK_COLS)})",
                     (task.id, task.work_order_id, task.sequence, task.description,
                      task.status.value, task.completed_by, task.completed_at, task.notes),
                     MaintenanceStateInvalidError, "Tarea de la orden")

    def update(self, task: MaintenanceTask) -> None:
        cursor = self._execute(
            "UPDATE maintenance_work_order_tasks SET status=?, completed_by=?, completed_at=?,"
            " notes=? WHERE id=? AND status='PENDING'",
            (task.status.value, task.completed_by, task.completed_at, task.notes, task.id))
        if cursor.rowcount == 0:
            raise AssetConcurrencyError("La tarea ya se cerró; recarga la orden")

    def get(self, task_id: str) -> MaintenanceTask | None:
        found = self._list("WHERE id=?", (task_id,))
        return found[0] if found else None

    def list_for_work_order(self, work_order_id: str) -> list[MaintenanceTask]:
        return self._list("WHERE work_order_id=?", (work_order_id,))

    def next_sequence(self, work_order_id: str) -> int:
        row = self._query_one("SELECT COALESCE(MAX(sequence), 0) AS n"
                              " FROM maintenance_work_order_tasks WHERE work_order_id=?",
                              (work_order_id,))
        return int(row["n"]) + 1

    def _list(self, where: str, params: tuple) -> list[MaintenanceTask]:
        rows = self._query(f"SELECT {', '.join(_TASK_COLS)} FROM maintenance_work_order_tasks"
                           f" {where} ORDER BY sequence", params)
        return [MaintenanceTask(**{**r, "status": MaintenanceTaskStatus(r["status"])})
                for r in rows]


_EXEC_COLS = ("id", "work_order_id", "started_by", "started_at", "ended_at", "ended_by",
              "end_reason")


class SqliteMaintenanceExecutionRepository(AssetsRepositoryBase):
    def open(self, execution: MaintenanceExecution) -> None:
        self._insert(f"INSERT INTO maintenance_work_order_executions ({', '.join(_EXEC_COLS)})"
                     f" VALUES ({', '.join('?' for _ in _EXEC_COLS)})",
                     tuple(getattr(execution, c) for c in _EXEC_COLS),
                     MaintenanceStateInvalidError, "Tramo de trabajo abierto")

    def close(self, execution: MaintenanceExecution) -> None:
        cursor = self._execute(
            "UPDATE maintenance_work_order_executions SET ended_at=?, ended_by=?, end_reason=?"
            " WHERE id=? AND ended_at IS NULL",
            (execution.ended_at, execution.ended_by, execution.end_reason, execution.id))
        if cursor.rowcount == 0:
            raise AssetConcurrencyError("El tramo de trabajo ya se cerró")

    def get_open(self, work_order_id: str) -> MaintenanceExecution | None:
        found = self._list("WHERE work_order_id=? AND ended_at IS NULL", (work_order_id,))
        return found[0] if found else None

    def list_for_work_order(self, work_order_id: str) -> list[MaintenanceExecution]:
        return self._list("WHERE work_order_id=?", (work_order_id,))

    def _list(self, where: str, params: tuple) -> list[MaintenanceExecution]:
        rows = self._query(f"SELECT {', '.join(_EXEC_COLS)} FROM"
                           f" maintenance_work_order_executions {where} ORDER BY started_at",
                           params)
        return [MaintenanceExecution(**r) for r in rows]


_RES_COLS = ("id", "work_order_id", "resource_type", "description", "quantity", "unit_cost",
             "currency_code", "employee_id", "supplier_id", "recorded_by", "recorded_at")


class SqliteMaintenanceResourceRepository(AssetsRepositoryBase):
    def save(self, resource: MaintenanceResource) -> None:
        self._insert(f"INSERT INTO maintenance_work_order_resources ({', '.join(_RES_COLS)})"
                     f" VALUES ({', '.join('?' for _ in _RES_COLS)})",
                     (resource.id, resource.work_order_id, resource.resource_type.value,
                      resource.description, str(resource.quantity), str(resource.unit_cost),
                      resource.currency_code, resource.employee_id, resource.supplier_id,
                      resource.recorded_by, resource.recorded_at),
                     MaintenanceStateInvalidError, "Recurso de la orden")

    def list_for_work_order(self, work_order_id: str) -> list[MaintenanceResource]:
        rows = self._query(f"SELECT {', '.join(_RES_COLS)} FROM"
                           " maintenance_work_order_resources WHERE work_order_id=?"
                           " ORDER BY recorded_at", (work_order_id,))
        return [MaintenanceResource(**{**r, "resource_type":
                                       MaintenanceResourceType(r["resource_type"]),
                                       "quantity": Decimal(r["quantity"]),
                                       "unit_cost": Decimal(r["unit_cost"])}) for r in rows]
