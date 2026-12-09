"""Ciclo de fondo del mantenimiento preventivo (§23, §39, §107; SDLC-ASSET-017).

Una pasada (idempotente, se puede repetir cuantas veces sea):

1. **Generación.** Cada plan activo vencido por calendario (``next_due_at`` ≤ hoy)
   o por medidor (lectura ≥ ``meter_next_due``) produce su orden de trabajo con
   ``GenerateMaintenanceWorkOrderUseCase`` — el mismo caso de uso que la
   pantalla: permiso, alcance, auditoría, outbox y folio — y, en la misma
   transacción, el plan avanza a su siguiente vencimiento. La clave única
   plan + vencimiento (``ux_maintenance_wo_plan_due``) impide duplicar la OT
   aunque dos estaciones corran a la vez o una pasada se corte a la mitad.
2. **Avisos** en la bandeja personal (``notification_inbox``) de quien puede
   asignar órdenes en la sucursal del activo: mantenimiento *próximo*
   (vence en los siguientes ``DUE_SOON_DAYS``) y *vencido* (la OT sigue sin
   empezar después de su vencimiento). ``dedupe_key`` hace idempotente la entrega.

El actor del ciclo es ``SYSTEM_USER``: sólo tiene el permiso de crear órdenes
y alcance de empresa; quien la solicitó (el sistema) nunca puede aprobarla.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from backend.application.assets.authorization import AssetAuthorizationPolicy
from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.scopes import (
    AssetDataScope,
    AssetScopeLevel,
    scope_covers_branch,
)
from backend.application.assets.use_cases.base import AssetCommandContext
from backend.domain.assets.enums import MaintenanceWorkOrderStatus
from backend.shared.ids import new_uuid

logger = logging.getLogger(__name__)

#: Actor de las órdenes generadas por el ciclo (queda en auditoría y en la OT).
SYSTEM_USER = "system:activos.mantenimiento"
#: Días de anticipación del aviso de «próximo» (configurable con SDLC-ASSET-031).
DUE_SOON_DAYS = 7
#: Una OT que sigue en estos estados después de su vencimiento está vencida.
_NOT_STARTED = frozenset({
    MaintenanceWorkOrderStatus.REQUESTED, MaintenanceWorkOrderStatus.APPROVED,
    MaintenanceWorkOrderStatus.SCHEDULED, MaintenanceWorkOrderStatus.ASSIGNED,
})
NOTICE_DUE_SOON = "ASSET_MAINTENANCE_DUE_SOON"
NOTICE_OVERDUE = "ASSET_MAINTENANCE_OVERDUE"


class _SystemChecker:
    """El ciclo sólo puede crear órdenes de trabajo."""

    def has_permission(self, user_id: str, permission_code: str) -> bool:
        return user_id == SYSTEM_USER and permission_code == AssetPermissions.WORK_ORDER_CREATE


class _CompanyScope:
    def resolve(self, user_id: str, permission: str) -> AssetDataScope:
        return AssetDataScope(level=AssetScopeLevel.COMPANY)


@dataclass(frozen=True, slots=True)
class MaintenanceCycleResult:
    generated: int = 0
    advanced: int = 0
    failed: int = 0
    notices: int = 0


def _due_date(wo) -> date | None:
    key = wo.plan_due_key or ""
    for raw in (key, wo.scheduled_at or ""):
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            continue
    return None


class MaintenanceScheduler:
    def __init__(self, connection, *, bus=None, scope_resolver=None, today=None) -> None:
        self._conn = connection
        self._bus = bus
        self._scope_resolver = scope_resolver
        self._today = today

    def _generator(self):
        from backend.application.assets.outbox_dispatcher import drain_asset_outbox
        from backend.application.assets.use_cases.maintenance_use_cases import (
            GenerateMaintenanceWorkOrderUseCase,
        )
        from backend.infrastructure.db.repositories.assets import AssetsUnitOfWork

        return GenerateMaintenanceWorkOrderUseCase(
            lambda: AssetsUnitOfWork(self._conn), AssetAuthorizationPolicy(_SystemChecker()),
            _CompanyScope(), after_commit=lambda: drain_asset_outbox(self._conn, self._bus))

    def run_once(self) -> MaintenanceCycleResult:
        today = self._today or date.today()
        generated, advanced, failed = self._generate(today)
        notices = self._notify(today)
        return MaintenanceCycleResult(generated=generated, advanced=advanced, failed=failed,
                                      notices=notices)

    # ── 1. generación ────────────────────────────────────────────────────────
    def _generate(self, today: date) -> tuple[int, int, int]:
        from backend.infrastructure.db.repositories.assets import (
            SqliteAssetMeterRepository,
            SqliteMaintenancePlanRepository,
        )

        plans = SqliteMaintenancePlanRepository(self._conn).list_active()
        meters = SqliteAssetMeterRepository(self._conn)
        generator = self._generator()
        generated = advanced = failed = 0
        for plan in plans:
            if plan.is_calendar_based:
                due = plan.is_due_on(today)
            else:
                meter = meters.get(plan.meter_id) if plan.meter_id else None
                due = meter is not None and plan.is_due_by_meter(meter.current_reading)
            if not due:
                continue
            result = generator.execute(
                AssetCommandContext(user_id=SYSTEM_USER, operation_id=new_uuid(),
                                    reason="Vencimiento del plan preventivo"),
                plan.id, advance_schedule=True, as_of=today)
            if not result.success:
                failed += 1
                logger.warning("Plan %s: no se generó la orden (%s)", plan.id, result.message)
                continue
            advanced += 1
            if not result.data.get("already_existed"):
                generated += 1
        return generated, advanced, failed

    # ── 2. avisos ────────────────────────────────────────────────────────────
    def _notify(self, today: date) -> int:
        from backend.infrastructure.db.repositories.assets import (
            SqliteAssetRepository,
            SqliteMaintenancePlanRepository,
            SqliteMaintenanceWorkOrderRepository,
        )
        from backend.infrastructure.db.repositories.assets.display_names import (
            SqliteAssetDisplayNames,
        )
        from backend.infrastructure.notifications.in_app_inbox_repository import (
            InAppInboxRepository,
        )

        resolver = self._scope_resolver
        if resolver is None:
            from backend.application.assets.scope_resolver import AssetScopeResolver
            resolver = AssetScopeResolver.from_connection(self._conn)
        users = SqliteAssetDisplayNames(self._conn).active_user_ids()
        if not users:
            return 0
        assets = SqliteAssetRepository(self._conn)
        inbox = InAppInboxRepository(self._conn)
        scopes: dict[str, AssetDataScope] = {}

        def recipients(branch_id: str | None) -> list[str]:
            chosen = []
            for user_id in users:
                if user_id not in scopes:
                    scopes[user_id] = resolver.resolve(user_id,
                                                       AssetPermissions.WORK_ORDER_ASSIGN)
                if scope_covers_branch(scopes[user_id], branch_id):
                    chosen.append(user_id)
            return chosen

        sent = 0
        horizon = today + timedelta(days=DUE_SOON_DAYS)
        for plan in SqliteMaintenancePlanRepository(self._conn).list_active():
            if not plan.is_calendar_based or plan.next_due_at is None:
                continue
            if not (today < plan.next_due_at <= horizon):
                continue
            asset = assets.get(plan.asset_id)
            if asset is None:
                continue
            title = f"Mantenimiento próximo: {asset.asset_number}"
            body = (f"{asset.name}: mantenimiento {plan.maintenance_type.value.lower()}"
                    f" vence el {plan.next_due_at.isoformat()}.")
            for user_id in recipients(asset.current_branch_id):
                sent += inbox.deliver(
                    recipient_user_id=user_id, kind=NOTICE_DUE_SOON, title=title, body=body,
                    data={"asset_id": asset.id, "maintenance_plan_id": plan.id,
                          "due": plan.next_due_at.isoformat()},
                    branch_id=asset.current_branch_id,
                    dedupe_key=f"assets:plan:{plan.id}:{plan.next_due_at.isoformat()}:{user_id}",
                    severity="info")
        for wo in SqliteMaintenanceWorkOrderRepository(self._conn).list_all_open():
            due = _due_date(wo)
            if wo.status not in _NOT_STARTED or due is None or due >= today:
                continue
            asset = assets.get(wo.asset_id)
            title = f"Mantenimiento vencido: {wo.work_order_number}"
            body = (f"{getattr(asset, 'name', '')}: la orden {wo.work_order_number} venció el"
                    f" {due.isoformat()} y sigue sin empezar.")
            for user_id in recipients(wo.branch_id):
                sent += inbox.deliver(
                    recipient_user_id=user_id, kind=NOTICE_OVERDUE, title=title, body=body,
                    data={"asset_id": wo.asset_id, "work_order_id": wo.id,
                          "due": due.isoformat()},
                    branch_id=wo.branch_id, dedupe_key=f"assets:wo:{wo.id}:overdue:{user_id}",
                    severity="warning")
        self._conn.commit()
        return int(sent)


def run_maintenance_cycle(connection, bus=None) -> MaintenanceCycleResult:
    """Punto de entrada del supervisor del shell; nunca rompe el ciclo de fondo."""
    try:
        return MaintenanceScheduler(connection, bus=bus).run_once()
    except Exception as exc:  # una base sin las tablas de Activos no tiene nada que hacer
        if "no such table" in str(exc):
            return MaintenanceCycleResult()
        raise
