"""Custodia y préstamos de Activos (SDLC-ASSET-014, migración 496).

Implementan ``AssetAssignmentRepositoryPort`` y ``AssetLoanRepositoryPort``. Una
segunda custodia/préstamo activo del mismo activo choca con el índice único
parcial y se traduce a ``AssetAssignmentConflictError``.
"""

from __future__ import annotations

from datetime import date

from backend.domain.assets.entities.asset_assignment import AssetAssignment
from backend.domain.assets.entities.asset_loan import AssetLoan
from backend.domain.assets.enums import AssetAssignmentType
from backend.domain.assets.exceptions import (
    AssetAssignmentConflictError,
    AssetLoanNotFoundError,
    AssetNotFoundError,
)
from backend.infrastructure.db.repositories.assets.base import (
    AssetsRepositoryBase,
    from_iso,
    to_iso,
)

_ASSIGNMENT_COLS = ("id", "asset_id", "assignment_type", "branch_id", "employee_id", "user_id",
                    "location_id", "assigned_by", "condition_at_assignment",
                    "condition_at_return", "notes", "operation_id", "assigned_at",
                    "returned_at", "returned_by")
_LOAN_COLS = ("id", "asset_id", "borrower", "borrower_kind", "branch_id", "expected_return_at",
              "authorized_by", "operation_id", "condition_out", "condition_in", "checkout_at",
              "returned_at", "returned_by")


def _assignment(row: dict) -> AssetAssignment:
    data = {k: row[k] for k in _ASSIGNMENT_COLS if k != "returned_by"}
    data["assignment_type"] = AssetAssignmentType(data["assignment_type"])
    return AssetAssignment(**data)


def _loan(row: dict) -> AssetLoan:
    data = {k: row[k] for k in _LOAN_COLS if k != "returned_by"}
    data["expected_return_at"] = from_iso(data["expected_return_at"])
    return AssetLoan(**data)


class SqliteAssetAssignmentRepository(AssetsRepositoryBase):
    def _many(self, where: str, params: tuple = ()) -> list[AssetAssignment]:
        return [_assignment(r) for r in self._query(
            f"SELECT {', '.join(_ASSIGNMENT_COLS)} FROM asset_assignments {where}"
            " ORDER BY assigned_at, rowid", params)]

    def save(self, assignment: AssetAssignment) -> None:
        values = {k: getattr(assignment, k, None) for k in _ASSIGNMENT_COLS}
        values["assignment_type"] = assignment.assignment_type.value
        self._insert(
            f"INSERT INTO asset_assignments ({', '.join(_ASSIGNMENT_COLS)})"
            f" VALUES ({', '.join('?' for _ in _ASSIGNMENT_COLS)})",
            tuple(values[k] for k in _ASSIGNMENT_COLS), AssetAssignmentConflictError,
            "Custodia activa")

    def close(self, assignment: AssetAssignment, *, returned_by: str) -> None:
        cursor = self._execute(
            "UPDATE asset_assignments SET returned_at=?, condition_at_return=?, returned_by=?"
            " WHERE id=? AND returned_at IS NULL",
            (assignment.returned_at, assignment.condition_at_return, returned_by,
             assignment.id))
        if cursor.rowcount == 0:
            raise AssetNotFoundError("La custodia no existe o ya fue devuelta")

    def update(self, assignment: AssetAssignment) -> None:
        self.close(assignment, returned_by=assignment.assigned_by or "")

    def get(self, assignment_id: str) -> AssetAssignment | None:
        found = self._many("WHERE id=?", (assignment_id,))
        return found[0] if found else None

    def get_active_for_asset(self, asset_id: str) -> AssetAssignment | None:
        found = self._many("WHERE asset_id=? AND returned_at IS NULL", (asset_id,))
        return found[0] if found else None

    def list_by_asset(self, asset_id: str) -> list[AssetAssignment]:
        return self._many("WHERE asset_id=?", (asset_id,))

    def list_active_by_employee(self, employee_id: str) -> list[AssetAssignment]:
        return self._many("WHERE employee_id=? AND returned_at IS NULL", (employee_id,))

    def list_active(self) -> list[AssetAssignment]:
        return self._many("WHERE returned_at IS NULL")


class SqliteAssetLoanRepository(AssetsRepositoryBase):
    def _many(self, where: str, params: tuple = ()) -> list[AssetLoan]:
        return [_loan(r) for r in self._query(
            f"SELECT {', '.join(_LOAN_COLS)} FROM asset_loans {where}"
            " ORDER BY checkout_at, rowid", params)]

    def save(self, loan: AssetLoan) -> None:
        values = {k: getattr(loan, k, None) for k in _LOAN_COLS}
        values["expected_return_at"] = to_iso(loan.expected_return_at)
        self._insert(
            f"INSERT INTO asset_loans ({', '.join(_LOAN_COLS)})"
            f" VALUES ({', '.join('?' for _ in _LOAN_COLS)})",
            tuple(values[k] for k in _LOAN_COLS), AssetAssignmentConflictError,
            "Préstamo activo")

    def close(self, loan: AssetLoan, *, returned_by: str) -> None:
        cursor = self._execute(
            "UPDATE asset_loans SET returned_at=?, condition_in=?, returned_by=?"
            " WHERE id=? AND returned_at IS NULL",
            (loan.returned_at, loan.condition_in, returned_by, loan.id))
        if cursor.rowcount == 0:
            raise AssetLoanNotFoundError("El préstamo no existe o ya fue devuelto")

    def update(self, loan: AssetLoan) -> None:
        self.close(loan, returned_by=loan.authorized_by)

    def get(self, loan_id: str) -> AssetLoan | None:
        found = self._many("WHERE id=?", (loan_id,))
        return found[0] if found else None

    def get_active_for_asset(self, asset_id: str) -> AssetLoan | None:
        found = self._many("WHERE asset_id=? AND returned_at IS NULL", (asset_id,))
        return found[0] if found else None

    def list_active(self) -> list[AssetLoan]:
        return self._many("WHERE returned_at IS NULL")

    def list_overdue(self, *, as_of: date | None = None) -> list[AssetLoan]:
        return self._many("WHERE returned_at IS NULL AND expected_return_at < ?",
                          ((as_of or date.today()).isoformat(),))

    def list_by_asset(self, asset_id: str) -> list[AssetLoan]:
        return self._many("WHERE asset_id=?", (asset_id,))
