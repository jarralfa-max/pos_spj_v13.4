"""Ejecución, tareas y recursos de una orden de trabajo (§22, SDLC-ASSET-016).

- ``MaintenanceTask``: paso de la orden (checklist operativo); se marca hecho
  o se omite con motivo, nunca se borra.
- ``MaintenanceExecution``: bitácora de tramos de trabajo (iniciar/reanudar
  abre un tramo, pausar/completar lo cierra) para medir horas reales.
- ``MaintenanceResource``: mano de obra, herramienta o servicio usado, con
  costo en ``Decimal``. Las refacciones de almacén NO van aquí (SDLC-ASSET-020:
  las reserva y consume Inventario). Es evidencia: nada se asienta desde
  Activos (SDLC-ASSET-019).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum

from backend.domain.assets.exceptions import (
    AssetDomainError,
    MaintenanceCostInvalidError,
    MaintenanceStateInvalidError,
)
from backend.shared.ids import new_uuid


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MaintenanceTaskStatus(str, Enum):
    PENDING = "PENDING"
    DONE = "DONE"
    SKIPPED = "SKIPPED"


class MaintenanceResourceType(str, Enum):
    LABOR = "LABOR"
    TOOL = "TOOL"
    SERVICE = "SERVICE"
    OTHER = "OTHER"


def to_decimal(value, what: str) -> Decimal:
    """Convierte a ``Decimal`` sin pasar por float; negativo o vacío es error."""
    if isinstance(value, float):
        raise MaintenanceCostInvalidError(f"{what}: usa Decimal o texto, no float")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise MaintenanceCostInvalidError(f"{what} inválido: {value!r}") from exc
    if not amount.is_finite() or amount < 0:
        raise MaintenanceCostInvalidError(f"{what} no puede ser negativo")
    return amount


@dataclass(slots=True)
class MaintenanceTask:
    id: str
    work_order_id: str
    sequence: int
    description: str
    status: MaintenanceTaskStatus = MaintenanceTaskStatus.PENDING
    completed_by: str | None = None
    completed_at: str | None = None
    notes: str = ""

    @classmethod
    def create(cls, work_order_id: str, sequence: int, description: str) -> "MaintenanceTask":
        if not (description or "").strip():
            raise AssetDomainError("La tarea requiere descripción")
        return cls(id=new_uuid(), work_order_id=work_order_id, sequence=int(sequence),
                   description=description.strip())

    def complete(self, user_id: str, notes: str = "") -> None:
        if self.status is not MaintenanceTaskStatus.PENDING:
            raise MaintenanceStateInvalidError("La tarea ya se cerró")
        self.status = MaintenanceTaskStatus.DONE
        self.completed_by = user_id
        self.completed_at = _utcnow()
        self.notes = notes or ""

    def skip(self, user_id: str, reason: str) -> None:
        if self.status is not MaintenanceTaskStatus.PENDING:
            raise MaintenanceStateInvalidError("La tarea ya se cerró")
        if not (reason or "").strip():
            raise AssetDomainError("Omitir una tarea requiere motivo")
        self.status = MaintenanceTaskStatus.SKIPPED
        self.completed_by = user_id
        self.completed_at = _utcnow()
        self.notes = reason.strip()


@dataclass(slots=True)
class MaintenanceExecution:
    id: str
    work_order_id: str
    started_by: str
    started_at: str = field(default_factory=_utcnow)
    ended_at: str | None = None
    ended_by: str | None = None
    end_reason: str = ""

    @classmethod
    def open(cls, work_order_id: str, user_id: str) -> "MaintenanceExecution":
        return cls(id=new_uuid(), work_order_id=work_order_id, started_by=user_id)

    def close(self, user_id: str, reason: str) -> None:
        if self.ended_at is not None:
            raise MaintenanceStateInvalidError("El tramo de trabajo ya se cerró")
        self.ended_at = _utcnow()
        self.ended_by = user_id
        self.end_reason = reason


@dataclass(slots=True)
class MaintenanceResource:
    id: str
    work_order_id: str
    resource_type: MaintenanceResourceType
    description: str
    quantity: Decimal
    unit_cost: Decimal
    currency_code: str = "MXN"
    employee_id: str | None = None
    supplier_id: str | None = None
    recorded_by: str | None = None
    recorded_at: str = field(default_factory=_utcnow)

    @classmethod
    def create(cls, work_order_id: str, resource_type, description: str, *, quantity,
               unit_cost, currency_code: str = "MXN", employee_id: str | None = None,
               supplier_id: str | None = None,
               recorded_by: str | None = None) -> "MaintenanceResource":
        if not (description or "").strip():
            raise AssetDomainError("El recurso requiere descripción")
        try:
            kind = (resource_type if isinstance(resource_type, MaintenanceResourceType)
                    else MaintenanceResourceType(resource_type))
        except ValueError as exc:
            raise AssetDomainError(f"Tipo de recurso inválido: {resource_type!r}") from exc
        qty = to_decimal(quantity, "Cantidad")
        if qty == 0:
            raise AssetDomainError("La cantidad del recurso debe ser mayor a cero")
        return cls(id=new_uuid(), work_order_id=work_order_id, resource_type=kind,
                   description=description.strip(), quantity=qty,
                   unit_cost=to_decimal(unit_cost, "Costo unitario"),
                   currency_code=currency_code, employee_id=employee_id,
                   supplier_id=supplier_id, recorded_by=recorded_by)

    @property
    def total_cost(self) -> Decimal:
        return self.quantity * self.unit_cost
