"""Mantenimiento: planes y órdenes de trabajo (§22-§28, §66, SDLC-ASSET-016).

Casos de uso de §66 más la ejecución de §22 (tareas, tramos de trabajo y
recursos). Cada uno: ``require()`` del permiso, alcance sobre el activo,
auditoría y evento en la misma transacción, idempotente por ``operation_id``.

- Folio ``OT-<sucursal>-000001`` desde el contador seguro de documentos.
- Prioridad de la orden: nunca menor que la criticidad del activo.
- Técnico interno por RRHH; proveedor externo por el maestro de Compras
  (debe ser comprable: lo externo se paga como CxP, decisión 2026-11-02).
- Costos en ``Decimal``/``Money``; capturar un costo exige además
  ``ACTIVOS.mantenimiento.costo.editar``. Activos no asienta ni paga:
  ``MAINTENANCE_COST_CONFIRMED`` hacia Finanzas/CxP es SDLC-ASSET-019.
- El activo durante la OT (decisión del responsable, 2026-12-08): al INICIAR la
  primera OT pasa a ``IN_MAINTENANCE`` por su máquina de estados; la OT guarda el
  estado previo (migración 500). Al completar o cancelar la ÚLTIMA OT iniciada
  regresa a ese estado, salvo que alguien lo haya cambiado (entonces no se pisa).
- Bloqueo con transferencias (decisión del responsable, 2026-12-09): no se inicia
  ni se reanuda una OT mientras el activo esté EN TRÁNSITO; solicitada, aprobada o
  preparada todavía no salió y no bloquea.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.use_cases.base import (
    AssetCommandContext,
    AssetUseCaseBase,
    Outcome,
)
from backend.application.assets.use_cases.registry_use_cases import (
    ENTITY_ASSET,
    _load,
    asset_snapshot,
)
from backend.domain.assets.entities.maintenance_execution import (
    MaintenanceExecution,
    MaintenanceResource,
    MaintenanceTask,
    MaintenanceTaskStatus,
    to_decimal,
)
from backend.domain.assets.entities.maintenance_plan import MaintenancePlan
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import (
    AssetCriticality,
    AssetStatus,
    MaintenanceFrequencyType,
    MaintenancePlanStatus,
    MaintenanceType,
    MaintenanceWorkOrderStatus,
)
from backend.domain.assets.events import AssetEvents
from backend.domain.assets.exceptions import (
    AssetConcurrencyError,
    AssetDomainError,
    AssetStateInvalidError,
    EmployeeLookupUnavailableError,
    MaintenanceCostInvalidError,
    MaintenancePlanNotFoundError,
    MaintenanceStateInvalidError,
    MaintenanceWorkOrderNotFoundError,
    SupplierLookupUnavailableError,
)
from backend.domain.assets.services.maintenance_transfer_policy import (
    ensure_work_order_can_start,
)
from backend.domain.finance.value_objects.money import Money

ENTITY_PLAN = "MAINTENANCE_PLAN"
ENTITY_WORK_ORDER = "WORK_ORDER"

_CRITICALITY_RANK = {AssetCriticality.LOW: 0, AssetCriticality.MEDIUM: 1,
                     AssetCriticality.HIGH: 2, AssetCriticality.CRITICAL: 3}
#: Un activo dado de baja, vendido, robado o perdido ya no recibe mantenimiento.
_NO_MAINTENANCE = frozenset({AssetStatus.DISPOSED, AssetStatus.SOLD, AssetStatus.DONATED,
                             AssetStatus.STOLEN, AssetStatus.LOST})


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _enum(enum_type: type[Enum], value, what: str):
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(value)
    except ValueError as exc:
        raise AssetDomainError(f"{what} inválido: {value!r}") from exc


def _date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise AssetDomainError(f"Fecha inválida: {value!r}") from exc


def priority_for(asset, requested=None) -> AssetCriticality:
    """La prioridad de una orden nunca es menor que la criticalidad del activo."""
    floor = asset.criticality or AssetCriticality.MEDIUM
    if requested in (None, ""):
        return floor
    wanted = _enum(AssetCriticality, requested, "Prioridad")
    return wanted if _CRITICALITY_RANK[wanted] >= _CRITICALITY_RANK[floor] else floor


def wo_snapshot(wo: MaintenanceWorkOrder) -> dict:
    return {
        "work_order_number": wo.work_order_number, "status": wo.status.value,
        "maintenance_type": wo.maintenance_type.value, "priority": wo.priority.value,
        "provider_type": wo.provider_type.value, "scheduled_at": wo.scheduled_at,
        "assigned_employee_id": wo.assigned_employee_id,
        "external_supplier_id": wo.external_supplier_id,
        "estimated_cost": None if wo.estimated_cost is None else str(wo.estimated_cost.amount),
        "actual_cost": None if wo.actual_cost is None else str(wo.actual_cost.amount),
        "downtime_minutes": wo.downtime_minutes, "approved_by": wo.approved_by_user_id,
        "asset_status_before_maintenance": None if wo.asset_status_before_maintenance is None
        else wo.asset_status_before_maintenance.value,
        "version": wo.version,
    }


def plan_snapshot(plan: MaintenancePlan) -> dict:
    return {
        "maintenance_type": plan.maintenance_type.value,
        "frequency_type": plan.frequency_type.value, "frequency_value": plan.frequency_value,
        "meter_trigger": plan.meter_trigger,
        "next_due_at": plan.next_due_at.isoformat() if plan.next_due_at else None,
        "priority": plan.priority.value, "status": plan.status.value,
        "estimated_cost": None if plan.estimated_cost is None
        else str(plan.estimated_cost.amount),
        "external_provider_id": plan.external_provider_id, "version": plan.version,
        "meter_id": plan.meter_id,
        "meter_next_due": None if plan.meter_next_due is None else str(plan.meter_next_due),
    }


class _MaintenanceUseCase(AssetUseCaseBase):
    def __init__(self, *args, employee_lookup=None, supplier_lookup=None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._employees = employee_lookup
        self._suppliers = supplier_lookup

    # ── referencias externas ────────────────────────────────────────────────
    def _require_employee(self, employee_id: str | None) -> None:
        if not employee_id:
            return
        if self._employees is None:
            raise EmployeeLookupUnavailableError("No hay consulta de empleados de RRHH configurada")
        employee = self._employees.find_by_id(employee_id)
        if employee is None or not employee.active:
            raise AssetDomainError("El técnico no existe en RRHH o está inactivo")

    def _require_supplier(self, supplier_id: str | None) -> None:
        if not supplier_id:
            return
        if self._suppliers is None:
            raise SupplierLookupUnavailableError("No hay consulta de proveedores de Compras configurada")
        supplier = self._suppliers.find_by_id(supplier_id)
        if supplier is None:
            raise AssetDomainError("El proveedor no existe en el maestro de Compras")
        if not supplier.active:
            raise AssetDomainError("El proveedor no está habilitado para compras")

    # ── dinero ──────────────────────────────────────────────────────────────
    def _cost(self, ctx: AssetCommandContext, value, what: str) -> Money | None:
        """Costo capturado por el usuario: Decimal y permiso de costo."""
        if value in (None, ""):
            return None
        if isinstance(value, Money):
            amount, currency = value.amount, value.currency_code
        else:
            amount, currency = to_decimal(value, what), "MXN"
        if amount < 0:
            raise MaintenanceCostInvalidError(f"{what} no puede ser negativo")
        self._auth.require(ctx.user_id, AssetPermissions.MAINTENANCE_COST_EDIT)
        return Money(amount, currency)

    # ── carga ───────────────────────────────────────────────────────────────
    @staticmethod
    def _plan(uow, plan_id: str, expected_version=None) -> MaintenancePlan:
        plan = uow.maintenance_plans.get(plan_id)
        if plan is None:
            raise MaintenancePlanNotFoundError(f"No existe el plan {plan_id}")
        if expected_version is not None and plan.version != int(expected_version):
            raise AssetConcurrencyError("El plan cambió desde que se leyó; recárgalo")
        return plan

    @staticmethod
    def _work_order(uow, work_order_id: str) -> MaintenanceWorkOrder:
        wo = uow.work_orders.get(work_order_id)
        if wo is None:
            raise MaintenanceWorkOrderNotFoundError(f"No existe la orden {work_order_id}")
        return wo

    @staticmethod
    def _maintainable(asset) -> None:
        if asset.status in _NO_MAINTENANCE:
            raise MaintenanceStateInvalidError(
                f"El activo {asset.asset_number} ya no admite mantenimiento"
                f" (estado {asset.status.value})")

    def _new_work_order(self, uow, ctx, asset, maintenance_type: MaintenanceType, *,
                        priority, plan: MaintenancePlan | None = None,
                        due_key: str | None = None, description: str = "",
                        reported_issue: str = "", estimated_cost: Money | None = None,
                        tasks=()) -> MaintenanceWorkOrder:
        number = uow.work_order_numbers.next_number(asset.current_branch_id)
        wo = MaintenanceWorkOrder.create(
            number, asset.id, maintenance_type, ctx.operation_id,
            created_by_user_id=ctx.user_id, maintenance_plan_id=plan.id if plan else None,
            priority=priority, description=description or "",
            reported_issue=reported_issue or "", estimated_cost=estimated_cost,
            branch_id=asset.current_branch_id, plan_due_key=due_key)
        wo.submit()                       # DRAFT → REQUESTED: espera aprobación (§84)
        uow.work_orders.save(wo)
        for sequence, text in enumerate([t for t in tasks if (t or "").strip()], start=1):
            uow.work_order_tasks.save(MaintenanceTask.create(wo.id, sequence, text))
        self._record(uow, ctx, entity_type=ENTITY_WORK_ORDER, entity_id=wo.id,
                     action="WORK_ORDER_CREATE",
                     event_name=AssetEvents.MAINTENANCE_WORK_ORDER_CREATED, asset=asset,
                     after=wo_snapshot(wo), work_order_id=wo.id,
                     work_order_number=wo.work_order_number,
                     maintenance_type=wo.maintenance_type.value, priority=wo.priority.value,
                     maintenance_plan_id=wo.maintenance_plan_id)
        return wo


# ── planes ───────────────────────────────────────────────────────────────────
class CreateMaintenancePlanUseCase(_MaintenanceUseCase):
    operation_type = "MAINTENANCE_PLAN_CREATE"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *, maintenance_type,
                frequency_type, frequency_value: int | None = None,
                meter_trigger: str | None = None, next_due_at=None, priority=None,
                estimated_duration_minutes: int | None = None, estimated_cost=None,
                assigned_team: str | None = None, external_provider_id: str | None = None,
                instructions: str = "", meter_id: str | None = None, meter_interval=None):
        permission = AssetPermissions.MAINTENANCE_PLAN_CREATE

        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, permission, asset)
            self._maintainable(asset)
            self._require_supplier(external_provider_id)
            frequency = _enum(MaintenanceFrequencyType, frequency_type, "Frecuencia")
            meter_fields: dict = {}
            trigger = meter_trigger
            if frequency is MaintenanceFrequencyType.METER_BASED:
                # SDLC-ASSET-017: el disparo es un medidor del activo y un intervalo.
                meter = uow.meters.get(meter_id) if meter_id else None
                if meter is None or meter.asset_id != asset.id:
                    raise AssetDomainError("El plan por medidor requiere un medidor del activo")
                interval = to_decimal(meter_interval, "Intervalo del medidor")
                if interval <= 0:
                    raise AssetDomainError("El intervalo del medidor debe ser mayor a cero")
                meter_fields = {"meter_id": meter.id, "meter_interval": interval,
                                "meter_next_due": meter.current_reading + interval}
                trigger = trigger or f"{interval} {meter.unit_label}"
            plan = MaintenancePlan.create(
                asset.id, _enum(MaintenanceType, maintenance_type, "Tipo de mantenimiento"),
                frequency, ctx.operation_id, next_due_at=_date(next_due_at),
                frequency_value=frequency_value, meter_trigger=trigger, **meter_fields,
                priority=priority_for(asset, priority),
                estimated_duration_minutes=estimated_duration_minutes,
                estimated_cost=self._cost(ctx, estimated_cost, "Costo estimado"),
                assigned_team=assigned_team, external_provider_id=external_provider_id,
                instructions=instructions or "", created_by_user_id=ctx.user_id)
            uow.maintenance_plans.save(plan)
            self._record(uow, ctx, entity_type=ENTITY_PLAN, entity_id=plan.id,
                         action="MAINTENANCE_PLAN_CREATE",
                         event_name=AssetEvents.MAINTENANCE_PLAN_CREATED, asset=asset,
                         after=plan_snapshot(plan), maintenance_plan_id=plan.id)
            return Outcome(plan.id, f"Plan de mantenimiento creado para {asset.asset_number}",
                           {"asset_id": asset.id})

        return self._run(ctx, permission, apply)


class UpdateMaintenancePlanUseCase(_MaintenanceUseCase):
    operation_type = "MAINTENANCE_PLAN_UPDATE"

    def execute(self, ctx: AssetCommandContext, plan_id: str, *, expected_version=None,
                status: str | None = None, **changes):
        permission = AssetPermissions.MAINTENANCE_PLAN_EDIT

        def apply(uow) -> Outcome:
            plan = self._plan(uow, plan_id, expected_version)
            asset = _load(uow, plan.asset_id)
            self._require_asset_scope(ctx, permission, asset)
            before = plan_snapshot(plan)
            parsed = dict(changes)
            if "maintenance_type" in parsed:
                parsed["maintenance_type"] = _enum(MaintenanceType, parsed["maintenance_type"],
                                                   "Tipo de mantenimiento")
            if "frequency_type" in parsed:
                parsed["frequency_type"] = _enum(MaintenanceFrequencyType,
                                                 parsed["frequency_type"], "Frecuencia")
            if "priority" in parsed:
                parsed["priority"] = priority_for(asset, parsed["priority"])
            if "next_due_at" in parsed:
                parsed["next_due_at"] = _date(parsed["next_due_at"])
            if "estimated_cost" in parsed:
                parsed["estimated_cost"] = self._cost(ctx, parsed["estimated_cost"],
                                                      "Costo estimado")
            if parsed.get("external_provider_id"):
                self._require_supplier(parsed["external_provider_id"])
            if parsed:
                plan.update_details(**parsed)
            if status:
                target = _enum(MaintenancePlanStatus, status, "Estado del plan")
                if target is MaintenancePlanStatus.PAUSED:
                    plan.pause()
                elif target is MaintenancePlanStatus.ACTIVE:
                    plan.resume()
                elif plan.status is not MaintenancePlanStatus.INACTIVE:
                    plan.deactivate()
            if not parsed and not status:
                raise AssetDomainError("No hay cambios que guardar")
            uow.maintenance_plans.update(plan)
            self._record(uow, ctx, entity_type=ENTITY_PLAN, entity_id=plan.id,
                         action="MAINTENANCE_PLAN_UPDATE",
                         event_name=AssetEvents.MAINTENANCE_PLAN_UPDATED, asset=asset,
                         before=before, after=plan_snapshot(plan), maintenance_plan_id=plan.id)
            return Outcome(plan.id, "Plan de mantenimiento actualizado",
                           {"version": plan.version})

        return self._run(ctx, permission, apply)


# ── órdenes de trabajo ───────────────────────────────────────────────────────
class GenerateMaintenanceWorkOrderUseCase(_MaintenanceUseCase):
    """OT desde un plan activo. Una sola orden por plan y vencimiento (§88)."""

    operation_type = "WORK_ORDER_GENERATE"

    def execute(self, ctx: AssetCommandContext, plan_id: str, *, due_key: str | None = None,
                tasks=(), advance_schedule: bool = False, as_of: date | None = None):
        """``advance_schedule`` (ciclo de fondo, SDLC-ASSET-017): en la misma
        transacción mueve el plan a su siguiente vencimiento, exista ya o no la
        orden de este vencimiento — así una pasada interrumpida se completa en
        la siguiente sin duplicar nada."""
        permission = AssetPermissions.WORK_ORDER_CREATE

        def apply(uow) -> Outcome:
            plan = self._plan(uow, plan_id)
            if plan.status is not MaintenancePlanStatus.ACTIVE:
                raise MaintenanceStateInvalidError("Sólo un plan activo genera órdenes")
            asset = _load(uow, plan.asset_id)
            self._require_asset_scope(ctx, permission, asset)
            self._maintainable(asset)
            key = due_key or plan_due_key(plan)
            existing = uow.work_orders.find_for_plan_due(plan.id, key) if key else None
            if existing is None:
                instructions = [line.strip() for line in (plan.instructions or "").splitlines()]
                wo = self._new_work_order(
                    uow, ctx, asset, plan.maintenance_type,
                    priority=priority_for(asset, plan.priority), plan=plan, due_key=key,
                    description=plan.instructions or "", estimated_cost=plan.estimated_cost,
                    tasks=tuple(tasks) or tuple(line for line in instructions if line))
            if advance_schedule:
                self._advance(uow, plan, as_of or date.today())
            if existing is not None:
                return Outcome(existing.id, f"La orden {existing.work_order_number} de ese"
                               " vencimiento ya existía",
                               {"work_order_number": existing.work_order_number,
                                "already_existed": True})
            return Outcome(wo.id, f"Orden {wo.work_order_number} generada",
                           {"work_order_number": wo.work_order_number})

        return self._run(ctx, permission, apply)

    @staticmethod
    def _advance(uow, plan: MaintenancePlan, today: date) -> None:
        if plan.is_calendar_based:
            plan.advance_calendar(today)
        else:
            meter = uow.meters.get(plan.meter_id) if plan.meter_id else None
            if meter is None:
                raise MaintenanceStateInvalidError("El plan por medidor no tiene medidor")
            plan.advance_meter(meter.current_reading)
        uow.maintenance_plans.update(plan)


def plan_due_key(plan: MaintenancePlan) -> str | None:
    """Identidad del vencimiento: fecha (calendario) o lectura (medidor)."""
    if plan.is_calendar_based:
        return plan.next_due_at.isoformat() if plan.next_due_at else None
    return f"METER:{plan.meter_next_due}" if plan.meter_next_due is not None else None


class CreateCorrectiveWorkOrderUseCase(_MaintenanceUseCase):
    operation_type = "WORK_ORDER_CREATE_CORRECTIVE"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *, reported_issue: str,
                description: str = "", priority=None,
                maintenance_type=MaintenanceType.CORRECTIVE.value, estimated_cost=None,
                tasks=()):
        permission = AssetPermissions.WORK_ORDER_CREATE

        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, permission, asset)
            self._maintainable(asset)
            if not (reported_issue or "").strip():
                raise AssetDomainError("Describe la falla reportada")
            kind = _enum(MaintenanceType, maintenance_type, "Tipo de mantenimiento")
            if kind is MaintenanceType.PREVENTIVE:
                raise AssetDomainError("Una orden preventiva nace de un plan")
            wo = self._new_work_order(
                uow, ctx, asset, kind, priority=priority_for(asset, priority),
                description=description, reported_issue=reported_issue.strip(),
                estimated_cost=self._cost(ctx, estimated_cost, "Costo estimado"), tasks=tasks)
            return Outcome(wo.id, f"Orden {wo.work_order_number} creada",
                           {"work_order_number": wo.work_order_number})

        return self._run(ctx, permission, apply)


class _WorkOrderStepUseCase(_MaintenanceUseCase):
    permission: str = ""
    action: str = ""
    event_name: str | None = None
    message: str = ""

    def _step(self, uow, wo: MaintenanceWorkOrder, asset, ctx, **kwargs) -> str | None:
        """Aplica el paso; puede devolver otro nombre de evento."""
        raise NotImplementedError

    def execute(self, ctx: AssetCommandContext, work_order_id: str, **kwargs):
        def apply(uow) -> Outcome:
            wo = self._work_order(uow, work_order_id)
            asset = _load(uow, wo.asset_id)
            self._require_asset_scope(ctx, self.permission, asset)
            before = wo_snapshot(wo)
            event = self._step(uow, wo, asset, ctx, **kwargs) or self.event_name
            uow.work_orders.update(wo)
            self._record(uow, ctx, entity_type=ENTITY_WORK_ORDER, entity_id=wo.id,
                         action=self.action, event_name=event, asset=asset, before=before,
                         after=wo_snapshot(wo), work_order_id=wo.id,
                         work_order_number=wo.work_order_number, status=wo.status.value)
            return Outcome(wo.id, f"{self.message}: {wo.work_order_number}",
                           {"status": wo.status.value,
                            "work_order_number": wo.work_order_number})

        return self._run(ctx, self.permission, apply)

    # ── el activo durante la OT (decisión del responsable, 2026-12-08) ──────
    @staticmethod
    def _other_holders(uow, wo: MaintenanceWorkOrder) -> list[MaintenanceWorkOrder]:
        """Otras OT iniciadas, sin terminar, que retienen al activo en mantenimiento.

        Sólo cuentan las que guardaron el estado previo: una OT iniciada antes de
        la migración 500 nunca retuvo al activo y no debe impedir que regrese.
        """
        return [o for o in uow.work_orders.list_open_for_asset(wo.asset_id)
                if o.id != wo.id and o.holds_asset_in_maintenance
                and o.asset_status_before_maintenance is not None]

    def _record_asset_status(self, uow, ctx, asset, wo, before: dict, action: str) -> None:
        after = asset_snapshot(asset)
        self._record(uow, ctx, entity_type=ENTITY_ASSET, entity_id=asset.id, action=action,
                     event_name=AssetEvents.ASSET_STATUS_CHANGED, asset=asset, before=before,
                     after=after, previous_status=before["status"],
                     new_status=after["status"], work_order_id=wo.id,
                     work_order_number=wo.work_order_number)

    def _hold_asset(self, uow, wo: MaintenanceWorkOrder, asset, ctx) -> None:
        """Primer inicio de la OT: el activo pasa a IN_MAINTENANCE y la OT guarda el
        estado previo. Si otra OT ya lo retiene, ésta hereda el estado previo a la
        primera; el activo no cambia."""
        if asset.status is AssetStatus.IN_MAINTENANCE:
            wo.asset_status_before_maintenance = next(
                (o.asset_status_before_maintenance for o in self._other_holders(uow, wo)),
                None)
            return
        before = asset_snapshot(asset)
        try:
            wo.asset_status_before_maintenance = asset.enter_maintenance()
        except AssetStateInvalidError as exc:
            raise MaintenanceStateInvalidError(
                f"No se puede iniciar la orden {wo.work_order_number}: {exc}") from exc
        uow.assets.update(asset)
        self._record_asset_status(uow, ctx, asset, wo, before, "MAINTENANCE_ENTER")

    def _release_asset(self, uow, wo: MaintenanceWorkOrder, asset, ctx) -> None:
        """La OT deja de retener al activo (completada o cancelada después de
        iniciarse). Regresa al estado previo sólo si era la última OT iniciada y el
        activo sigue en IN_MAINTENANCE; si alguien lo cambió, no se pisa."""
        previous = wo.asset_status_before_maintenance
        if previous is None or self._other_holders(uow, wo):
            return
        if asset.status is not AssetStatus.IN_MAINTENANCE:
            # Sólo auditoría: el cambio de otra persona prevalece.
            self._record(uow, ctx, entity_type=ENTITY_ASSET, entity_id=asset.id,
                         action="MAINTENANCE_EXIT_SKIPPED", event_name=None, asset=asset,
                         after={"status": asset.status.value, "work_order_id": wo.id,
                                "work_order_number": wo.work_order_number,
                                "asset_status_before_maintenance": previous.value})
            return
        before = asset_snapshot(asset)
        asset.leave_maintenance(previous)
        uow.assets.update(asset)
        self._record_asset_status(uow, ctx, asset, wo, before, "MAINTENANCE_EXIT")

    @staticmethod
    def _close_open_execution(uow, wo, ctx, reason: str) -> None:
        execution = uow.work_order_executions.get_open(wo.id)
        if execution is not None:
            execution.close(ctx.user_id, reason)
            uow.work_order_executions.close(execution)


class ApproveMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    operation_type = "WORK_ORDER_APPROVE"
    permission = AssetPermissions.WORK_ORDER_APPROVE
    action = "WORK_ORDER_APPROVE"
    event_name = AssetEvents.MAINTENANCE_WORK_ORDER_APPROVED
    message = "Orden aprobada"

    def _step(self, uow, wo, asset, ctx, **_):
        wo.approve(ctx.user_id)        # §84: quien la solicitó no la aprueba (dominio)


class AssignMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    """Programa (si está aprobada) y asigna técnico de RRHH o proveedor de Compras."""

    operation_type = "WORK_ORDER_ASSIGN"
    permission = AssetPermissions.WORK_ORDER_ASSIGN
    action = "WORK_ORDER_ASSIGN"
    event_name = AssetEvents.MAINTENANCE_WORK_ORDER_ASSIGNED
    message = "Orden asignada"

    def _step(self, uow, wo, asset, ctx, *, employee_id: str | None = None,
              supplier_id: str | None = None, scheduled_at: str | None = None,
              under_warranty: bool = False, **_):
        self._require_employee(employee_id)
        self._require_supplier(supplier_id)
        if wo.status is MaintenanceWorkOrderStatus.APPROVED:
            wo.schedule(scheduled_at or _utcnow())
        elif scheduled_at:
            wo.scheduled_at = scheduled_at
        wo.assign(employee_id=employee_id, supplier_id=supplier_id,
                  under_warranty=under_warranty)


class StartMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    """Inicia o reanuda (desde pausa o espera); abre un tramo de trabajo."""

    operation_type = "WORK_ORDER_START"
    permission = AssetPermissions.WORK_ORDER_START
    action = "WORK_ORDER_START"
    event_name = AssetEvents.MAINTENANCE_STARTED
    message = "Orden en proceso"

    def _step(self, uow, wo, asset, ctx, **_):
        # Decisión 2026-12-09: si el activo está en tránsito no está aquí.
        ensure_work_order_can_start(wo, asset.asset_number,
                                    uow.transfers.get_open_for_asset(asset.id))
        resumed = wo.status is not MaintenanceWorkOrderStatus.ASSIGNED
        if not resumed:
            self._hold_asset(uow, wo, asset, ctx)
        if wo.status in (MaintenanceWorkOrderStatus.WAITING_PARTS,
                         MaintenanceWorkOrderStatus.WAITING_PROVIDER):
            wo.resume_from_wait()
        else:
            wo.start()
        uow.work_order_executions.open(MaintenanceExecution.open(wo.id, ctx.user_id))
        return AssetEvents.MAINTENANCE_RESUMED if resumed else None


class PauseMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    """Pausa, o pone en espera de refacciones/proveedor; cierra el tramo abierto."""

    operation_type = "WORK_ORDER_PAUSE"
    permission = AssetPermissions.WORK_ORDER_PAUSE
    action = "WORK_ORDER_PAUSE"
    event_name = AssetEvents.MAINTENANCE_PAUSED
    message = "Orden en pausa"

    def _step(self, uow, wo, asset, ctx, *, waiting_for: str | None = None, **_):
        if waiting_for == "PARTS":
            wo.wait_for_parts()
        elif waiting_for == "PROVIDER":
            wo.wait_for_provider()
        elif waiting_for in (None, ""):
            wo.pause()
        else:
            raise AssetDomainError(f"Motivo de espera inválido: {waiting_for!r}")
        self._close_open_execution(uow, wo, ctx, wo.status.value)


class CompleteMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    """Completa con resolución. Costo real: capturado (exige permiso de costo) o,
    si no se captura, la suma de los recursos registrados. Sólo evidencia."""

    operation_type = "WORK_ORDER_COMPLETE"
    permission = AssetPermissions.WORK_ORDER_COMPLETE
    action = "WORK_ORDER_COMPLETE"
    event_name = AssetEvents.MAINTENANCE_COMPLETED
    message = "Orden completada"

    def _step(self, uow, wo, asset, ctx, *, resolution: str = "", actual_cost=None,
              downtime_minutes: int | None = None, root_cause: str = "", **_):
        pending = [t for t in uow.work_order_tasks.list_for_work_order(wo.id)
                   if t.status is MaintenanceTaskStatus.PENDING]
        if pending:
            raise MaintenanceStateInvalidError(
                f"Hay {len(pending)} tarea(s) pendiente(s): márcalas hechas u omítelas con motivo")
        if downtime_minutes is not None and int(downtime_minutes) < 0:
            raise AssetDomainError("El tiempo fuera de servicio no puede ser negativo")
        cost = self._cost(ctx, actual_cost, "Costo real")
        if cost is None:
            total = sum((r.total_cost for r in
                         uow.work_order_resources.list_for_work_order(wo.id)), Decimal("0"))
            cost = Money(total)
        wo.complete(cost, resolution, downtime_minutes=downtime_minutes,
                    root_cause=root_cause or "")
        self._close_open_execution(uow, wo, ctx, "COMPLETED")
        self._release_asset(uow, wo, asset, ctx)


class CloseMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    operation_type = "WORK_ORDER_CLOSE"
    permission = AssetPermissions.WORK_ORDER_CLOSE
    action = "WORK_ORDER_CLOSE"
    event_name = AssetEvents.MAINTENANCE_CLOSED
    message = "Orden cerrada"

    def _step(self, uow, wo, asset, ctx, **_):
        wo.close()


class CancelMaintenanceWorkOrderUseCase(_WorkOrderStepUseCase):
    operation_type = "WORK_ORDER_CANCEL"
    permission = AssetPermissions.WORK_ORDER_CANCEL
    action = "WORK_ORDER_CANCEL"
    event_name = AssetEvents.MAINTENANCE_CANCELLED
    message = "Orden cancelada"

    def _step(self, uow, wo, asset, ctx, **_):
        if not (ctx.reason or "").strip():
            raise AssetDomainError("Cancelar una orden requiere motivo")
        was_holding = wo.holds_asset_in_maintenance
        wo.cancel(ctx.reason.strip())
        self._close_open_execution(uow, wo, ctx, "CANCELLED")
        if was_holding:                    # una OT iniciada y cancelada también restaura
            self._release_asset(uow, wo, asset, ctx)


# ── ejecución: tareas y recursos (§22) ───────────────────────────────────────
_OPEN_FOR_EXECUTION = frozenset({
    MaintenanceWorkOrderStatus.REQUESTED, MaintenanceWorkOrderStatus.APPROVED,
    MaintenanceWorkOrderStatus.SCHEDULED, MaintenanceWorkOrderStatus.ASSIGNED,
    MaintenanceWorkOrderStatus.IN_PROGRESS, MaintenanceWorkOrderStatus.PAUSED,
    MaintenanceWorkOrderStatus.WAITING_PARTS, MaintenanceWorkOrderStatus.WAITING_PROVIDER,
})


def _require_open(wo: MaintenanceWorkOrder) -> None:
    if wo.status not in _OPEN_FOR_EXECUTION:
        raise MaintenanceStateInvalidError(
            f"La orden {wo.work_order_number} ya no admite cambios ({wo.status.value})")


class AddWorkOrderTaskUseCase(_MaintenanceUseCase):
    operation_type = "WORK_ORDER_TASK_ADD"

    def execute(self, ctx: AssetCommandContext, work_order_id: str, *, description: str):
        permission = AssetPermissions.WORK_ORDER_CREATE

        def apply(uow) -> Outcome:
            wo = self._work_order(uow, work_order_id)
            asset = _load(uow, wo.asset_id)
            self._require_asset_scope(ctx, permission, asset)
            _require_open(wo)
            task = MaintenanceTask.create(wo.id, uow.work_order_tasks.next_sequence(wo.id),
                                          description)
            uow.work_order_tasks.save(task)
            self._record(uow, ctx, entity_type=ENTITY_WORK_ORDER, entity_id=wo.id,
                         action="WORK_ORDER_TASK_ADD", event_name=None, asset=asset,
                         after={"task_id": task.id, "description": task.description})
            return Outcome(task.id, "Tarea agregada", {"work_order_id": wo.id})

        return self._run(ctx, permission, apply)


class CompleteWorkOrderTaskUseCase(_MaintenanceUseCase):
    """Marca hecha una tarea, u omítela con motivo (``skip=True`` + ``ctx.reason``)."""

    operation_type = "WORK_ORDER_TASK_COMPLETE"

    def execute(self, ctx: AssetCommandContext, task_id: str, *, skip: bool = False,
                notes: str = ""):
        permission = AssetPermissions.WORK_ORDER_START

        def apply(uow) -> Outcome:
            task = uow.work_order_tasks.get(task_id)
            if task is None:
                raise MaintenanceWorkOrderNotFoundError(f"No existe la tarea {task_id}")
            wo = self._work_order(uow, task.work_order_id)
            asset = _load(uow, wo.asset_id)
            self._require_asset_scope(ctx, permission, asset)
            _require_open(wo)
            if skip:
                task.skip(ctx.user_id, ctx.reason)
            else:
                task.complete(ctx.user_id, notes)
            uow.work_order_tasks.update(task)
            self._record(uow, ctx, entity_type=ENTITY_WORK_ORDER, entity_id=wo.id,
                         action="WORK_ORDER_TASK_SKIP" if skip else "WORK_ORDER_TASK_DONE",
                         event_name=None, asset=asset,
                         after={"task_id": task.id, "status": task.status.value})
            return Outcome(task.id, "Tarea omitida" if skip else "Tarea hecha",
                           {"work_order_id": wo.id})

        return self._run(ctx, permission, apply)


class RecordWorkOrderResourceUseCase(_MaintenanceUseCase):
    """Mano de obra, herramienta o servicio usado. Costo distinto de cero exige
    permiso de costo. Sin refacciones de almacén (SDLC-ASSET-020)."""

    operation_type = "WORK_ORDER_RESOURCE_RECORD"

    def execute(self, ctx: AssetCommandContext, work_order_id: str, *, resource_type: str,
                description: str, quantity, unit_cost="0", employee_id: str | None = None,
                supplier_id: str | None = None):
        permission = AssetPermissions.WORK_ORDER_START

        def apply(uow) -> Outcome:
            wo = self._work_order(uow, work_order_id)
            asset = _load(uow, wo.asset_id)
            self._require_asset_scope(ctx, permission, asset)
            _require_open(wo)
            self._require_employee(employee_id)
            self._require_supplier(supplier_id)
            resource = MaintenanceResource.create(
                wo.id, resource_type, description, quantity=quantity, unit_cost=unit_cost,
                employee_id=employee_id, supplier_id=supplier_id, recorded_by=ctx.user_id)
            if resource.unit_cost != 0:
                self._auth.require(ctx.user_id, AssetPermissions.MAINTENANCE_COST_EDIT)
            uow.work_order_resources.save(resource)
            self._record(uow, ctx, entity_type=ENTITY_WORK_ORDER, entity_id=wo.id,
                         action="WORK_ORDER_RESOURCE_RECORD", event_name=None, asset=asset,
                         after={"resource_id": resource.id,
                                "resource_type": resource.resource_type.value,
                                "quantity": str(resource.quantity),
                                "unit_cost": str(resource.unit_cost)})
            return Outcome(resource.id, "Recurso registrado", {"work_order_id": wo.id})

        return self._run(ctx, permission, apply)
