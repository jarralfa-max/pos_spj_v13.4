"""Asset — the core EAM aggregate (§11, §16-17).

This is a DISTINCT entity from ``backend.domain.finance.entities.fixed_asset.
FixedAsset``. Asset owns the physical/operational lifecycle (classification,
location, custody, condition, status); FixedAsset owns accounting value and
depreciation. They correlate by id via events, never merge
(`docs/refactor/assets_finance_boundary_map.md`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from backend.domain.assets.enums import (
    AssetCondition,
    AssetCriticality,
    AssetOwnershipType,
    AssetStatus,
    AssetTransferStatus,
    AssetWarrantyStatus,
)
from backend.domain.assets.exceptions import (
    AssetConditionInvalidError,
    AssetDomainError,
    AssetStateInvalidError,
    AssetTransferNotAllowedError,
)
from backend.shared.ids import new_uuid

_TERMINAL_STATUSES = frozenset({
    AssetStatus.DISPOSED, AssetStatus.SOLD, AssetStatus.DONATED,
    AssetStatus.STOLEN, AssetStatus.LOST,
})

# §16: allowed status transitions for the domain-level lifecycle methods this
# phase implements (commission/suspend/reactivate). Later phases (custody,
# transfers, maintenance, disposal — ASSET-4..12) add their own guarded
# transitions on top of this table rather than opening it up generically.
_SUSPENDABLE_STATUSES = frozenset({
    AssetStatus.AVAILABLE, AssetStatus.ASSIGNED, AssetStatus.IN_USE, AssetStatus.LOANED,
})

#: Estados desde los que una OT iniciada lleva el activo a IN_MAINTENANCE y a los
#: que regresa al terminarla (decisión del responsable, 2026-12-08). Un préstamo se
#: devuelve antes de repararlo; borrador, extraviado, baja pendiente y terminales no
#: entran a mantenimiento.
_MAINTAINABLE_STATUSES = frozenset({
    AssetStatus.AVAILABLE, AssetStatus.ASSIGNED, AssetStatus.IN_USE,
    AssetStatus.OUT_OF_SERVICE,
})


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class Asset:
    id: str
    asset_number: str
    name: str
    asset_category_id: str
    operation_id: str
    description: str = ""
    manufacturer: str = ""
    model: str = ""
    serial_number: str | None = None
    acquisition_date: date | None = None
    commissioned_at: str | None = None
    origin_branch_id: str | None = None
    current_branch_id: str | None = None
    current_location_id: str | None = None
    custodian_user_id: str | None = None
    responsible_employee_id: str | None = None
    supplier_id: str | None = None
    purchase_reference_id: str | None = None
    financial_asset_id: str | None = None  # correlates to FixedAsset.id, read-only link
    status: AssetStatus = AssetStatus.DRAFT
    condition: AssetCondition = AssetCondition.NEW
    criticality: AssetCriticality = AssetCriticality.MEDIUM
    ownership_type: AssetOwnershipType = AssetOwnershipType.OWNED
    warranty_status: AssetWarrantyStatus = AssetWarrantyStatus.NONE
    expected_useful_life_months: int | None = None
    operational_start_date: date | None = None
    notes: str = ""
    created_by_user_id: str | None = None
    version: int = 1
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)

    @classmethod
    def create(cls, asset_number: str, name: str, asset_category_id: str,
               operation_id: str, *, created_by_user_id: str | None = None,
               origin_branch_id: str | None = None,
               current_branch_id: str | None = None, **extra) -> "Asset":
        if not asset_number or not asset_number.strip():
            raise AssetDomainError("Asset.asset_number is required")
        if not name or not name.strip():
            raise AssetDomainError("Asset.name is required")
        if not asset_category_id:
            raise AssetDomainError("Asset.asset_category_id is required")
        if not operation_id:
            raise AssetDomainError("Asset.operation_id is required")
        return cls(
            id=new_uuid(), asset_number=asset_number.strip(), name=name.strip(),
            asset_category_id=asset_category_id, operation_id=operation_id,
            created_by_user_id=created_by_user_id,
            origin_branch_id=origin_branch_id,
            current_branch_id=current_branch_id or origin_branch_id,
            **extra,
        )

    def _touch(self) -> None:
        # SDLC-ASSET-008: version sirve para concurrencia optimista; sube en cada mutación.
        self.version += 1
        self.updated_at = _utcnow()

    def _assert_not_terminal(self) -> None:
        if self.status in _TERMINAL_STATUSES:
            raise AssetStateInvalidError(
                f"No se puede modificar un activo en estado terminal {self.status.value}")

    def commission(self, *, operational_start_date: date | None = None) -> None:
        if self.status is not AssetStatus.DRAFT:
            raise AssetStateInvalidError(
                f"Solo un activo en DRAFT puede comisionarse (estado actual: {self.status.value})")
        self.status = AssetStatus.AVAILABLE
        self.commissioned_at = _utcnow()
        self.operational_start_date = operational_start_date or date.today()
        self._touch()

    def suspend(self, reason: str = "") -> None:
        self._assert_not_terminal()
        if self.status not in _SUSPENDABLE_STATUSES:
            raise AssetStateInvalidError(
                f"No se puede suspender un activo en estado {self.status.value}")
        self.status = AssetStatus.OUT_OF_SERVICE
        if reason:
            self.notes = f"{self.notes}\n[SUSPEND] {reason}".strip()
        self._touch()

    def reactivate(self) -> None:
        if self.status is not AssetStatus.OUT_OF_SERVICE:
            raise AssetStateInvalidError(
                f"Solo un activo OUT_OF_SERVICE puede reactivarse (estado actual: {self.status.value})")
        self.status = AssetStatus.AVAILABLE
        self._touch()

    def change_condition(self, new_condition: AssetCondition) -> None:
        self._assert_not_terminal()
        if not isinstance(new_condition, AssetCondition):
            raise AssetConditionInvalidError(f"Condición de activo inválida: {new_condition!r}")
        self.condition = new_condition
        self._touch()

    def change_criticality(self, new_criticality: AssetCriticality) -> None:
        self._assert_not_terminal()
        self.criticality = new_criticality
        self._touch()

    def relocate(self, branch_id: str, location_id: str | None) -> None:
        """Cambia de ubicación dentro de la MISMA sucursal (§20, SDLC-ASSET-008).

        Cambiar de sucursal sólo es posible con una transferencia recibida
        (``apply_transfer``). La primera colocación de un activo sin sucursal
        todavía se permite.
        """
        self._assert_not_terminal()
        if not branch_id:
            raise AssetDomainError("Asset.relocate requires a branch_id")
        if self.current_branch_id and branch_id != self.current_branch_id:
            raise AssetTransferNotAllowedError(
                "Cambiar de sucursal sólo es posible mediante una transferencia")
        self.current_branch_id = branch_id
        self.current_location_id = location_id
        self._touch()

    def apply_transfer(self, transfer) -> None:
        """Aplica una ``AssetTransfer`` RECIBIDA: el activo pasa a la sucursal y
        ubicación de destino (única vía para cambiar de sucursal, §20)."""
        self._assert_not_terminal()
        if transfer.asset_id != self.id:
            raise AssetTransferNotAllowedError("La transferencia es de otro activo")
        if transfer.status is not AssetTransferStatus.RECEIVED:
            raise AssetTransferNotAllowedError(
                f"Sólo una transferencia recibida mueve el activo (estado: {transfer.status.value})")
        if self.current_branch_id and transfer.source_branch_id != self.current_branch_id:
            raise AssetTransferNotAllowedError(
                "La sucursal de origen de la transferencia no es la sucursal actual del activo")
        self.current_branch_id = transfer.destination_branch_id
        self.current_location_id = transfer.destination_location_id
        self._touch()

    def is_available_for_assignment(self) -> bool:
        return self.status is AssetStatus.AVAILABLE

    # ── mantenimiento (§25, decisión del 2026-12-08) ────────────────────────
    def enter_maintenance(self) -> AssetStatus:
        """Estado previo → IN_MAINTENANCE al iniciar una orden de trabajo.

        Devuelve el estado previo para que la orden lo guarde y el activo regrese
        a él al terminarla (``leave_maintenance``). El custodio se conserva.
        """
        if self.status not in _MAINTAINABLE_STATUSES:
            hint = (" (devuelve primero el préstamo)" if self.status is AssetStatus.LOANED
                    else "")
            raise AssetStateInvalidError(
                f"El activo {self.asset_number} no puede entrar a mantenimiento en estado"
                f" {self.status.value}{hint}")
        previous = self.status
        self.status = AssetStatus.IN_MAINTENANCE
        self._touch()
        return previous

    def leave_maintenance(self, restore_to: AssetStatus) -> None:
        """IN_MAINTENANCE → el estado que tenía antes de la primera orden abierta."""
        if self.status is not AssetStatus.IN_MAINTENANCE:
            raise AssetStateInvalidError(
                f"El activo no está en mantenimiento (estado actual: {self.status.value})")
        if restore_to not in _MAINTAINABLE_STATUSES:
            raise AssetStateInvalidError(
                f"Un activo no regresa de mantenimiento a {getattr(restore_to, 'value', restore_to)}")
        self.status = restore_to
        self._touch()

    # ── custodia y préstamos (§19, §21, SDLC-ASSET-014) ─────────────────────
    def assign_custody(self, *, user_id: str | None, employee_id: str | None) -> None:
        """AVAILABLE → ASSIGNED; el activo guarda a su custodio vigente."""
        self._assert_not_terminal()
        if self.status is not AssetStatus.AVAILABLE:
            raise AssetStateInvalidError(
                f"Sólo un activo disponible se asigna (estado actual: {self.status.value})")
        if not user_id and not employee_id:
            raise AssetDomainError("La custodia requiere un usuario o un empleado")
        self.custodian_user_id = user_id
        self.responsible_employee_id = employee_id
        self.status = AssetStatus.ASSIGNED
        self._touch()

    def release_custody(self) -> None:
        """ASSIGNED → AVAILABLE al devolver; se limpia el custodio."""
        if self.status is not AssetStatus.ASSIGNED:
            raise AssetStateInvalidError(
                f"El activo no está asignado (estado actual: {self.status.value})")
        self.custodian_user_id = None
        self.responsible_employee_id = None
        self.status = AssetStatus.AVAILABLE
        self._touch()

    def lend(self) -> None:
        """AVAILABLE → LOANED (préstamo temporal, §21)."""
        self._assert_not_terminal()
        if self.status is not AssetStatus.AVAILABLE:
            raise AssetStateInvalidError(
                f"Sólo un activo disponible se presta (estado actual: {self.status.value})")
        self.status = AssetStatus.LOANED
        self._touch()

    def receive_from_loan(self) -> None:
        if self.status is not AssetStatus.LOANED:
            raise AssetStateInvalidError(
                f"El activo no está prestado (estado actual: {self.status.value})")
        self.status = AssetStatus.AVAILABLE
        self._touch()
