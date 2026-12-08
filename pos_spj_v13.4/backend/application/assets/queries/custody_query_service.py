"""Consultas de custodia y préstamos (SDLC-ASSET-014).

Quién tiene cada equipo: custodias y préstamos activos dentro del alcance del
usuario, historial por activo y opciones para los diálogos (activos
disponibles, empleados de RRHH). Nunca un UUID en pantalla.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from backend.application.assets.scopes import AssetDataScope, scope_covers_asset
from backend.domain.assets.enums import AssetStatus


@dataclass(frozen=True, slots=True)
class CustodyRowDTO:
    id: str
    kind: str                      # CUSTODY | LOAN
    asset_id: str
    asset_number: str
    asset_name: str
    holder_name: str
    branch_name: str | None
    since: str
    until: str | None = None
    expected_return_at: str | None = None
    overdue: bool = False
    condition_out: str | None = None
    condition_in: str | None = None
    active: bool = True


class AssetCustodyQueryService:
    def __init__(self, assets, assignments, loans, *, names=None, employees=None) -> None:
        self._assets = assets
        self._assignments = assignments
        self._loans = loans
        self._names = names
        self._employees = employees

    def _holder(self, *, employee_id: str | None, user_id: str | None) -> str:
        if employee_id and self._employees is not None:
            try:
                employee = self._employees.find_by_id(employee_id)
            except Exception:
                employee = None
            if employee is not None:
                return employee.name
        if user_id and self._names is not None:
            name = self._names.user_name(user_id)
            if name:
                return name
        return "—"

    def _branch(self, branch_id: str | None) -> str | None:
        if not branch_id or self._names is None:
            return None
        return self._names.branch_name(branch_id)

    def _visible(self, scope: AssetDataScope, asset_id: str):
        asset = self._assets.get(asset_id)
        return asset if scope_covers_asset(scope, asset) else None

    def _assignment_row(self, asset, a) -> CustodyRowDTO:
        return CustodyRowDTO(
            id=a.id, kind="CUSTODY", asset_id=asset.id, asset_number=asset.asset_number,
            asset_name=asset.name,
            holder_name=self._holder(employee_id=a.employee_id, user_id=a.user_id),
            branch_name=self._branch(a.branch_id), since=a.assigned_at, until=a.returned_at,
            condition_out=a.condition_at_assignment, condition_in=a.condition_at_return,
            active=a.returned_at is None)

    def _loan_row(self, asset, loan, as_of: date) -> CustodyRowDTO:
        kind = loan.borrower_kind
        return CustodyRowDTO(
            id=loan.id, kind="LOAN", asset_id=asset.id, asset_number=asset.asset_number,
            asset_name=asset.name,
            holder_name=self._holder(employee_id=loan.borrower if kind == "EMPLOYEE" else None,
                                     user_id=loan.borrower if kind == "USER" else None),
            branch_name=self._branch(loan.branch_id), since=loan.checkout_at,
            until=loan.returned_at, expected_return_at=loan.expected_return_at.isoformat(),
            overdue=loan.is_overdue(as_of=as_of), condition_out=loan.condition_out,
            condition_in=loan.condition_in, active=loan.returned_at is None)

    def active_custody(self, *, scope: AssetDataScope) -> list[CustodyRowDTO]:
        rows = []
        for assignment in self._assignments.list_active():
            asset = self._visible(scope, assignment.asset_id)
            if asset is not None:
                rows.append(self._assignment_row(asset, assignment))
        return rows

    def active_loans(self, *, scope: AssetDataScope,
                     as_of: date | None = None) -> list[CustodyRowDTO]:
        today = as_of or date.today()
        rows = []
        for loan in self._loans.list_active():
            asset = self._visible(scope, loan.asset_id)
            if asset is not None:
                rows.append(self._loan_row(asset, loan, today))
        return rows

    def history(self, asset_id: str, *, scope: AssetDataScope) -> list[CustodyRowDTO]:
        asset = self._visible(scope, asset_id)
        if asset is None:
            return []
        today = date.today()
        rows = [self._assignment_row(asset, a) for a in self._assignments.list_by_asset(asset_id)]
        rows += [self._loan_row(asset, loan, today) for loan in self._loans.list_by_asset(asset_id)]
        return sorted(rows, key=lambda r: r.since)

    def available_assets(self, *, scope: AssetDataScope) -> list[tuple[str, str]]:
        """Activos que se pueden asignar o prestar (disponibles, en el alcance)."""
        return [(a.id, f"{a.asset_number} · {a.name}") for a in self._assets.list_all()
                if a.status is AssetStatus.AVAILABLE and scope_covers_asset(scope, a)]

    def search_employees(self, text: str, *, branch_id: str | None = None):
        if self._employees is None:
            return []
        return [(e.id, e.name) for e in self._employees.search(text, branch_id=branch_id)]
