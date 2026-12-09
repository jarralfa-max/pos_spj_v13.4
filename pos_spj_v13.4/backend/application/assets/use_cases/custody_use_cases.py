"""Casos de uso de custodia y préstamos (§65, SDLC-ASSET-014).

Assign / Return / Loan / ReturnLoaned. Historial completo (devolver cierra la
fila, nunca la sobrescribe) y una sola custodia o préstamo activo por activo
(restricción en BD, migración 496). El empleado se valida contra RRHH por
``EmployeeLookupPort``; Activos nunca duplica empleados.
"""

from __future__ import annotations

from datetime import date

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.use_cases.base import (
    AssetCommandContext,
    AssetUseCaseBase,
    Outcome,
)
from backend.application.assets.use_cases.registry_use_cases import _load, asset_snapshot
from backend.domain.assets.entities.asset_assignment import AssetAssignment
from backend.domain.assets.entities.asset_loan import AssetLoan
from backend.domain.assets.enums import AssetAssignmentType, AssetCondition
from backend.domain.assets.events import AssetEvents
from backend.domain.assets.exceptions import (
    AssetDomainError,
    AssetLoanNotFoundError,
    AssetLocationNotFoundError,
    AssetNotFoundError,
    EmployeeLookupUnavailableError,
)

ENTITY_ASSIGNMENT = "ASSIGNMENT"
ENTITY_LOAN = "LOAN"


class _CustodyUseCase(AssetUseCaseBase):
    def __init__(self, *args, employee_lookup=None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._employees = employee_lookup

    def _require_employee(self, employee_id: str | None) -> None:
        if not employee_id:
            return
        if self._employees is None:
            raise EmployeeLookupUnavailableError(
                "No hay consulta de empleados de RRHH configurada")
        employee = self._employees.find_by_id(employee_id)
        if employee is None or not employee.active:
            raise AssetDomainError("El empleado no existe en RRHH o está inactivo")


def _condition(value) -> AssetCondition | None:
    if value in (None, ""):
        return None
    try:
        return value if isinstance(value, AssetCondition) else AssetCondition(value)
    except ValueError as exc:
        raise AssetDomainError(f"Condición inválida: {value!r}") from exc


def _require_no_open_transfer(uow, asset) -> None:
    """SDLC-ASSET-015: un activo con transferencia abierta no se asigna ni se presta."""
    transfers = getattr(uow, "transfers", None)
    if transfers is not None and transfers.get_open_for_asset(asset.id) is not None:
        raise AssetDomainError("El activo tiene una transferencia abierta")


class AssignAssetUseCase(_CustodyUseCase):
    operation_type = "ASSET_ASSIGN"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *,
                employee_id: str | None = None, user_id: str | None = None,
                assignment_type: str = AssetAssignmentType.CUSTODY.value,
                location_id: str | None = None, notes: str = ""):
        def apply(uow) -> Outcome:
            kind = AssetAssignmentType(assignment_type)
            if kind is AssetAssignmentType.TEMPORARY_LOAN:
                raise AssetDomainError("Un préstamo se registra como préstamo, no como custodia")
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, AssetPermissions.ASSIGN, asset)
            self._require_employee(employee_id)
            _require_no_open_transfer(uow, asset)
            before = asset_snapshot(asset)
            if location_id and location_id != asset.current_location_id:
                location = uow.locations.get(location_id)
                if location is None or location.branch_id != asset.current_branch_id:
                    raise AssetLocationNotFoundError(
                        "La ubicación no existe en la sucursal del activo")
                asset.relocate(asset.current_branch_id, location_id)
            asset.assign_custody(user_id=user_id, employee_id=employee_id)
            assignment = AssetAssignment.create(
                asset.id, kind, asset.current_branch_id, ctx.operation_id,
                employee_id=employee_id, user_id=user_id,
                location_id=asset.current_location_id, assigned_by=ctx.user_id,
                condition_at_assignment=asset.condition.value)
            assignment.notes = notes or ""
            uow.assignments.save(assignment)
            uow.assets.update(asset)
            self._record(uow, ctx, entity_type=ENTITY_ASSIGNMENT, entity_id=assignment.id,
                         action="ASSIGN", event_name=AssetEvents.ASSET_ASSIGNED, asset=asset,
                         before=before, after=asset_snapshot(asset),
                         assignment_id=assignment.id, employee_id=employee_id,
                         custodian_user_id=user_id, assignment_type=kind.value)
            return Outcome(assignment.id, f"Activo {asset.asset_number} asignado",
                           {"asset_id": asset.id})

        return self._run(ctx, AssetPermissions.ASSIGN, apply)


class ReturnAssetUseCase(_CustodyUseCase):
    operation_type = "ASSET_RETURN"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *, condition=None):
        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, AssetPermissions.RETURN, asset)
            assignment = uow.assignments.get_active_for_asset(asset.id)
            if assignment is None:
                raise AssetNotFoundError("El activo no tiene custodia activa")
            before = asset_snapshot(asset)
            returned_condition = _condition(condition)
            assignment.return_custody(
                returned_condition.value if returned_condition else None)
            uow.assignments.close(assignment, returned_by=ctx.user_id)
            asset.release_custody()
            if returned_condition and returned_condition is not asset.condition:
                asset.change_condition(returned_condition)
            uow.assets.update(asset)
            self._record(uow, ctx, entity_type=ENTITY_ASSIGNMENT, entity_id=assignment.id,
                         action="RETURN", event_name=AssetEvents.ASSET_RETURNED, asset=asset,
                         before=before, after=asset_snapshot(asset),
                         assignment_id=assignment.id, employee_id=assignment.employee_id,
                         custodian_user_id=assignment.user_id)
            return Outcome(assignment.id, f"Activo {asset.asset_number} devuelto",
                           {"asset_id": asset.id})

        return self._run(ctx, AssetPermissions.RETURN, apply)


class LoanAssetUseCase(_CustodyUseCase):
    operation_type = "ASSET_LOAN"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *,
                expected_return_at, borrower_employee_id: str | None = None,
                borrower_user_id: str | None = None, condition_out=None):
        def apply(uow) -> Outcome:
            if bool(borrower_employee_id) == bool(borrower_user_id):
                raise AssetDomainError("Indica un empleado o un usuario que recibe el préstamo")
            due = (date.fromisoformat(expected_return_at)
                   if isinstance(expected_return_at, str) else expected_return_at)
            if due is None or due < date.today():
                raise AssetDomainError("La fecha de regreso no puede ser anterior a hoy")
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, AssetPermissions.LOAN_CREATE, asset)
            self._require_employee(borrower_employee_id)
            _require_no_open_transfer(uow, asset)
            before = asset_snapshot(asset)
            out = _condition(condition_out) or asset.condition
            asset.lend()
            loan = AssetLoan.create(
                asset.id, borrower_employee_id or borrower_user_id, due,
                ctx.authorized_by or ctx.user_id, ctx.operation_id, condition_out=out.value,
                borrower_kind="EMPLOYEE" if borrower_employee_id else "USER",
                branch_id=asset.current_branch_id)
            uow.loans.save(loan)
            uow.assets.update(asset)
            self._record(uow, ctx, entity_type=ENTITY_LOAN, entity_id=loan.id, action="LOAN",
                         event_name=AssetEvents.ASSET_LOANED, asset=asset, before=before,
                         after=asset_snapshot(asset), loan_id=loan.id,
                         borrower=loan.borrower, borrower_kind=loan.borrower_kind,
                         expected_return_at=due.isoformat())
            return Outcome(loan.id, f"Activo {asset.asset_number} prestado",
                           {"asset_id": asset.id})

        return self._run(ctx, AssetPermissions.LOAN_CREATE, apply)


class ReturnLoanedAssetUseCase(_CustodyUseCase):
    operation_type = "ASSET_LOAN_RETURN"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *, condition_in=None):
        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, AssetPermissions.LOAN_RETURN, asset)
            loan = uow.loans.get_active_for_asset(asset.id)
            if loan is None:
                raise AssetLoanNotFoundError("El activo no tiene préstamo activo")
            before = asset_snapshot(asset)
            returned_condition = _condition(condition_in)
            loan.return_loan(returned_condition.value if returned_condition else None)
            uow.loans.close(loan, returned_by=ctx.user_id)
            asset.receive_from_loan()
            if returned_condition and returned_condition is not asset.condition:
                asset.change_condition(returned_condition)
            uow.assets.update(asset)
            self._record(uow, ctx, entity_type=ENTITY_LOAN, entity_id=loan.id,
                         action="LOAN_RETURN", event_name=AssetEvents.ASSET_LOAN_RETURNED,
                         asset=asset, before=before, after=asset_snapshot(asset),
                         loan_id=loan.id, overdue=loan.expected_return_at < date.today())
            return Outcome(loan.id, f"Préstamo de {asset.asset_number} devuelto",
                           {"asset_id": asset.id})

        return self._run(ctx, AssetPermissions.LOAN_RETURN, apply)
