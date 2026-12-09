"""Consultas del tablero y la agenda de mantenimiento (§95-§96, SDLC-ASSET-018).

La pantalla no decide nada: aquí se calcula, con la fecha de hoy, el indicador
de §96 de cada orden (vencido, hoy, próximo, bloqueado, esperando proveedor), el
rango de la agenda (día, semana o mes) y las opciones de los formularios
(activos con mantenimiento, técnicos de RRHH, proveedores de Compras, medidores).
Todo filtrado por el alcance del usuario. Nunca un UUID en pantalla.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from backend.application.assets.scopes import AssetDataScope, scope_covers_asset
from backend.domain.assets.enums import AssetStatus, MaintenanceWorkOrderStatus as S

STATUS_LABELS = {
    "DRAFT": "Borrador", "REQUESTED": "Solicitada", "APPROVED": "Aprobada",
    "SCHEDULED": "Programada", "ASSIGNED": "Asignada", "IN_PROGRESS": "En proceso",
    "PAUSED": "En pausa", "WAITING_PARTS": "Esperando refacciones",
    "WAITING_PROVIDER": "Esperando proveedor", "COMPLETED": "Completada",
    "CLOSED": "Cerrada", "CANCELLED": "Cancelada",
}
TYPE_LABELS = {
    "PREVENTIVE": "Preventivo", "CORRECTIVE": "Correctivo",
    "PREDICTIVE_FUTURE": "Predictivo", "INSPECTION": "Inspección",
    "CALIBRATION": "Calibración", "SAFETY": "Seguridad", "WARRANTY": "Garantía",
    "EMERGENCY": "Emergencia",
}
PRIORITY_LABELS = {"LOW": "Baja", "MEDIUM": "Media", "HIGH": "Alta", "CRITICAL": "Crítica"}
METER_LABELS = {"HOURS": "Horas", "KILOMETERS": "Kilómetros", "CYCLES": "Ciclos",
                "ENERGY": "Energía", "CUSTOM": "Medidor"}

#: Indicadores de §96 (código → etiqueta).
INDICATOR_OVERDUE = "OVERDUE"
INDICATOR_TODAY = "TODAY"
INDICATOR_UPCOMING = "UPCOMING"
INDICATOR_BLOCKED = "BLOCKED"
INDICATOR_WAITING_PROVIDER = "WAITING_PROVIDER"
INDICATOR_LABELS = {
    INDICATOR_OVERDUE: "Vencido", INDICATOR_TODAY: "Hoy", INDICATOR_UPCOMING: "Próximo",
    INDICATOR_BLOCKED: "Bloqueado", INDICATOR_WAITING_PROVIDER: "Esperando proveedor",
}
#: Días que cuentan como «próximo» (mismo horizonte que los avisos de SDLC-ASSET-017).
UPCOMING_DAYS = 7

AGENDA_VIEWS = ("DAY", "WEEK", "MONTH")
_NO_MAINTENANCE = frozenset({AssetStatus.DISPOSED, AssetStatus.SOLD, AssetStatus.DONATED,
                             AssetStatus.STOLEN, AssetStatus.LOST})
_FINISHED = frozenset({S.COMPLETED, S.CLOSED, S.CANCELLED})


@dataclass(frozen=True, slots=True)
class WorkOrderRowDTO:
    id: str
    work_order_number: str
    asset_id: str
    asset_number: str
    asset_name: str
    maintenance_type_label: str
    status: str
    status_label: str
    priority_label: str
    due_date: str | None
    assigned_name: str
    indicator: str | None
    indicator_label: str


def due_date_of(wo) -> date | None:
    """Vencimiento de la orden: el del plan (fecha) o, si no, la fecha programada."""
    for raw in (wo.plan_due_key or "", wo.scheduled_at or ""):
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            continue
    return None


def indicator_for(wo, today: date) -> str | None:
    status = wo.status
    if status is S.WAITING_PROVIDER:
        return INDICATOR_WAITING_PROVIDER
    if status in (S.PAUSED, S.WAITING_PARTS):
        return INDICATOR_BLOCKED
    if status in _FINISHED:
        return None
    due = due_date_of(wo)
    if due is None:
        return None
    if due < today:
        return INDICATOR_OVERDUE
    if due == today:
        return INDICATOR_TODAY
    if due <= today + timedelta(days=UPCOMING_DAYS):
        return INDICATOR_UPCOMING
    return None


def agenda_range(view: str, anchor: date) -> tuple[date, date]:
    """Rango inclusivo de la agenda: el día, su semana (lunes a domingo) o su mes."""
    if view == "DAY":
        return anchor, anchor
    if view == "WEEK":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=6)
    if view == "MONTH":
        start = anchor.replace(day=1)
        following = (start + timedelta(days=32)).replace(day=1)
        return start, following - timedelta(days=1)
    raise ValueError(f"Vista de agenda inválida: {view!r}")


class AssetMaintenanceQueryService:
    def __init__(self, assets, work_orders, *, tasks=None, meters=None, names=None,
                 employees=None, suppliers=None) -> None:
        self._assets = assets
        self._work_orders = work_orders
        self._tasks = tasks
        self._meters = meters
        self._names = names
        self._employees = employees
        self._suppliers = suppliers

    # ── filas ────────────────────────────────────────────────────────────────
    def _assigned(self, wo) -> str:
        if wo.external_supplier_id and self._suppliers is not None:
            try:
                ref = self._suppliers.find_by_id(wo.external_supplier_id)
            except Exception:
                ref = None
            return ref.name if ref else "Proveedor externo"
        if wo.assigned_employee_id and self._employees is not None:
            try:
                ref = self._employees.find_by_id(wo.assigned_employee_id)
            except Exception:
                ref = None
            return ref.name if ref else "Técnico"
        return "—"

    def _rows(self, orders, scope: AssetDataScope, today: date) -> list[WorkOrderRowDTO]:
        rows = []
        cache: dict[str, object] = {}
        for wo in orders:
            if wo.asset_id not in cache:
                cache[wo.asset_id] = self._assets.get(wo.asset_id)
            asset = cache[wo.asset_id]
            if asset is None or not scope_covers_asset(scope, asset):
                continue
            due = due_date_of(wo)
            indicator = indicator_for(wo, today)
            rows.append(WorkOrderRowDTO(
                id=wo.id, work_order_number=wo.work_order_number, asset_id=asset.id,
                asset_number=asset.asset_number, asset_name=asset.name,
                maintenance_type_label=TYPE_LABELS.get(wo.maintenance_type.value,
                                                       wo.maintenance_type.value),
                status=wo.status.value,
                status_label=STATUS_LABELS.get(wo.status.value, wo.status.value),
                priority_label=PRIORITY_LABELS.get(wo.priority.value, wo.priority.value),
                due_date=due.isoformat() if due else None, assigned_name=self._assigned(wo),
                indicator=indicator, indicator_label=INDICATOR_LABELS.get(indicator, "")))
        return rows

    def board(self, *, scope: AssetDataScope, branch_id: str | None = None,
              today: date | None = None) -> list[WorkOrderRowDTO]:
        """Órdenes abiertas y las completadas que esperan cierre."""
        today = today or date.today()
        orders = list(self._work_orders.list_all_open(branch_id=branch_id))
        orders += [wo for wo in self._work_orders.list_by_status(S.COMPLETED.value)
                   if not branch_id or wo.branch_id == branch_id]
        return self._rows(orders, scope, today)

    def agenda(self, *, scope: AssetDataScope, view: str, anchor: date,
               today: date | None = None) -> list[WorkOrderRowDTO]:
        start, end = agenda_range(view, anchor)
        today = today or date.today()
        orders = [wo for wo in self._work_orders.list_recent(limit=2000)
                  if wo.status is not S.CANCELLED and (due := due_date_of(wo)) is not None
                  and start <= due <= end]
        rows = self._rows(orders, scope, today)
        return sorted(rows, key=lambda r: (r.due_date or "", r.work_order_number))

    # ── opciones de formularios ─────────────────────────────────────────────
    def work_order_assets(self, *, scope: AssetDataScope) -> list[tuple[str, str]]:
        return [(a.id, f"{a.asset_number} · {a.name}") for a in self._assets.list_all()
                if a.status not in _NO_MAINTENANCE and a.status is not AssetStatus.DRAFT
                and scope_covers_asset(scope, a)]

    def technicians(self, text: str = "", *, branch_id: str | None = None):
        if self._employees is None:
            return []
        return [(e.id, e.name) for e in self._employees.search(text, branch_id=branch_id)]

    def suppliers(self, text: str = ""):
        if self._suppliers is None:
            return []
        return [(s.id, s.name) for s in self._suppliers.search(text) if s.active]

    def meters(self, *, scope: AssetDataScope) -> list[tuple[str, str]]:
        if self._meters is None:
            return []
        options = []
        for asset in self._assets.list_all():
            if asset.status in _NO_MAINTENANCE or not scope_covers_asset(scope, asset):
                continue
            for meter in self._meters.list_for_asset(asset.id):
                kind = METER_LABELS.get(meter.meter_type.value, meter.meter_type.value)
                options.append((meter.id, f"{asset.asset_number} · {kind}"
                                f" ({meter.current_reading} {meter.unit_label})"))
        return options

    def pending_tasks(self, work_order_id: str) -> list[tuple[str, str]]:
        if self._tasks is None:
            return []
        return [(t.id, t.description) for t in self._tasks.list_for_work_order(work_order_id)
                if t.status.value == "PENDING"]
