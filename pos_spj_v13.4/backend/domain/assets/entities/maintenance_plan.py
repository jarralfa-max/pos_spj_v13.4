"""MaintenancePlan — preventive maintenance schedule for an asset (ASSET-6, §23).

Frequencies are enumerated (``MaintenanceFrequencyType``), never hardcoded
strings. ``estimated_cost`` is an evidence figure only — it is never posted
to Finance from here (see docs/refactor/assets_finance_boundary_map.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from backend.domain.assets.enums import (
    AssetCriticality,
    MaintenanceFrequencyType,
    MaintenancePlanStatus,
    MaintenanceType,
)
from backend.domain.assets.exceptions import AssetDomainError, MaintenanceStateInvalidError
from backend.domain.finance.value_objects.money import Money
from backend.shared.ids import new_uuid


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class MaintenancePlan:
    id: str
    asset_id: str
    maintenance_type: MaintenanceType
    frequency_type: MaintenanceFrequencyType
    operation_id: str
    frequency_value: int | None = None
    meter_trigger: str | None = None
    next_due_at: date | None = None
    priority: AssetCriticality = AssetCriticality.MEDIUM
    estimated_duration_minutes: int | None = None
    estimated_cost: Money | None = None
    assigned_team: str | None = None
    external_provider_id: str | None = None
    instructions: str = ""
    status: MaintenancePlanStatus = MaintenancePlanStatus.ACTIVE
    created_by_user_id: str | None = None
    #: SDLC-ASSET-017: disparo estructurado por medidor (en vez de texto libre).
    meter_id: str | None = None
    meter_interval: Decimal | None = None
    meter_next_due: Decimal | None = None
    version: int = 1
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)

    @classmethod
    def create(cls, asset_id: str, maintenance_type: MaintenanceType,
               frequency_type: MaintenanceFrequencyType, operation_id: str,
               *, next_due_at: date | None = None, **extra) -> "MaintenancePlan":
        if not asset_id:
            raise AssetDomainError("MaintenancePlan.asset_id is required")
        if frequency_type is MaintenanceFrequencyType.CUSTOM and not extra.get("frequency_value"):
            raise AssetDomainError(
                "MaintenancePlan with CUSTOM frequency requires frequency_value")
        if frequency_type is MaintenanceFrequencyType.METER_BASED and not extra.get("meter_trigger"):
            raise AssetDomainError(
                "MaintenancePlan with METER_BASED frequency requires meter_trigger")
        return cls(
            id=new_uuid(), asset_id=asset_id, maintenance_type=maintenance_type,
            frequency_type=frequency_type, operation_id=operation_id,
            next_due_at=next_due_at, **extra,
        )

    #: Campos que se editan después de crear el plan (SDLC-ASSET-016).
    EDITABLE_FIELDS = ("maintenance_type", "frequency_type", "frequency_value",
                       "meter_trigger", "next_due_at", "priority",
                       "estimated_duration_minutes", "estimated_cost", "assigned_team",
                       "external_provider_id", "instructions")

    def update_details(self, **changes) -> None:
        if self.status is MaintenancePlanStatus.INACTIVE:
            raise MaintenanceStateInvalidError("No se edita un plan inactivo")
        unknown = set(changes) - set(self.EDITABLE_FIELDS)
        if unknown:
            raise AssetDomainError(f"Campos no editables del plan: {sorted(unknown)}")
        for name, value in changes.items():
            setattr(self, name, value)
        if self.frequency_type is MaintenanceFrequencyType.CUSTOM and not self.frequency_value:
            raise AssetDomainError(
                "MaintenancePlan with CUSTOM frequency requires frequency_value")
        if self.frequency_type is MaintenanceFrequencyType.METER_BASED and not self.meter_trigger:
            raise AssetDomainError(
                "MaintenancePlan with METER_BASED frequency requires meter_trigger")
        self.version += 1
        self.updated_at = _utcnow()

    def reschedule(self, next_due_at: date) -> None:
        if self.status is not MaintenancePlanStatus.ACTIVE:
            raise MaintenanceStateInvalidError(
                f"No se puede reprogramar un plan en estado {self.status.value}")
        self.next_due_at = next_due_at
        self.version += 1
        self.updated_at = _utcnow()

    def pause(self) -> None:
        if self.status is not MaintenancePlanStatus.ACTIVE:
            raise MaintenanceStateInvalidError(
                f"No se puede pausar un plan en estado {self.status.value}")
        self.status = MaintenancePlanStatus.PAUSED
        self.version += 1
        self.updated_at = _utcnow()

    def resume(self) -> None:
        if self.status is not MaintenancePlanStatus.PAUSED:
            raise MaintenanceStateInvalidError(
                f"No se puede reanudar un plan en estado {self.status.value}")
        self.status = MaintenancePlanStatus.ACTIVE
        self.version += 1
        self.updated_at = _utcnow()

    def deactivate(self) -> None:
        self.status = MaintenancePlanStatus.INACTIVE
        self.version += 1
        self.updated_at = _utcnow()

    # ── vencimientos (SDLC-ASSET-017) ───────────────────────────────────────
    def _step(self, current: date) -> date:
        kind = self.frequency_type
        if kind is MaintenanceFrequencyType.DAILY:
            return current + timedelta(days=1)
        if kind is MaintenanceFrequencyType.WEEKLY:
            return current + timedelta(days=7)
        if kind is MaintenanceFrequencyType.CUSTOM:
            return current + timedelta(days=int(self.frequency_value or 0) or 1)
        months = _MONTHS.get(kind)
        if months is None:
            raise MaintenanceStateInvalidError(
                f"La frecuencia {kind.value} no vence por calendario")
        return _add_months(current, months)

    @property
    def is_calendar_based(self) -> bool:
        return self.frequency_type is not MaintenanceFrequencyType.METER_BASED

    def is_due_on(self, today: date) -> bool:
        return (self.status is MaintenancePlanStatus.ACTIVE and self.is_calendar_based
                and self.next_due_at is not None and self.next_due_at <= today)

    def is_due_by_meter(self, current_reading: Decimal) -> bool:
        return (self.status is MaintenancePlanStatus.ACTIVE and not self.is_calendar_based
                and self.meter_next_due is not None and current_reading >= self.meter_next_due)

    def advance_calendar(self, today: date) -> None:
        """Avanza al primer vencimiento posterior a ``today``. Los periodos
        atrasados no se acumulan: una OT cubre el vencimiento atendido."""
        if self.next_due_at is None:
            raise MaintenanceStateInvalidError("El plan no tiene próximo vencimiento")
        nxt = self._step(self.next_due_at)
        while nxt <= today:
            nxt = self._step(nxt)
        self.next_due_at = nxt
        self.version += 1
        self.updated_at = _utcnow()

    def advance_meter(self, current_reading: Decimal) -> None:
        if not self.meter_interval or self.meter_interval <= 0 or self.meter_next_due is None:
            raise MaintenanceStateInvalidError("El plan no tiene intervalo de medidor")
        nxt = self.meter_next_due + self.meter_interval
        while nxt <= current_reading:
            nxt += self.meter_interval
        self.meter_next_due = nxt
        self.version += 1
        self.updated_at = _utcnow()


_MONTHS = {
    MaintenanceFrequencyType.MONTHLY: 1,
    MaintenanceFrequencyType.QUARTERLY: 3,
    MaintenanceFrequencyType.SEMIANNUAL: 6,
    MaintenanceFrequencyType.ANNUAL: 12,
}


def _add_months(value: date, months: int) -> date:
    """Mismo día del mes destino; si no existe (31 → 30/28), el último día."""
    month_index = value.month - 1 + months
    year, month = value.year + month_index // 12, month_index % 12 + 1
    for day in (value.day, 30, 29, 28):
        try:
            return date(year, month, min(value.day, day))
        except ValueError:
            continue
    return date(year, month, 28)
