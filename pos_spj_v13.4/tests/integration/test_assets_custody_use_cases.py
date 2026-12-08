"""SDLC-ASSET-014 — custodia y préstamos de activos sobre SQLite real.

Assign/Return/Loan/ReturnLoaned con historial, una sola custodia activa por
activo (restricción en BD), empleado validado contra RRHH sin duplicarlo,
denegación sin permiso, doble envío y consulta de quién tiene cada equipo.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.custody_query_service import AssetCustodyQueryService
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import (
    AssignAssetUseCase,
    LoanAssetUseCase,
    ReturnAssetUseCase,
    ReturnLoanedAssetUseCase,
)
from backend.domain.assets.entities.asset_assignment import AssetAssignment
from backend.domain.assets.enums import AssetAssignmentType
from backend.domain.assets.events import AssetEvents
from backend.domain.assets.exceptions import AssetAssignmentConflictError
from backend.infrastructure.db.repositories.assets import (
    SqliteAssetAssignmentRepository,
    SqliteAssetLoanRepository,
    SqliteAssetRepository,
)
from backend.infrastructure.db.repositories.assets.display_names import SqliteAssetDisplayNames
from backend.shared.ids import new_uuid
from tests.integration._assets_harness import (
    Checker,
    build,
    branch,
    copy_of,
    count,
    create_available_asset,
    ctx,
    employee,
    migrated_connection,
)


@pytest.fixture(scope="module")
def _migrated():
    conn = migrated_connection()
    yield conn
    conn.close()


@pytest.fixture
def conn(_migrated):
    mem = copy_of(_migrated)
    yield mem
    mem.close()


def _uc(conn, cls, **kw):
    return build(conn, cls, employee_lookup=HrEmployeeLookup(conn), **kw)


class TestCustody:
    def test_assign_and_return_keep_full_history(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        ana = employee(conn, b)
        r = _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id, employee_id=ana)
        assert r.success, r.message
        asset = SqliteAssetRepository(conn).get(asset_id)
        assert asset.status.value == "ASSIGNED" and asset.responsible_employee_id == ana

        back = _uc(conn, ReturnAssetUseCase).execute(ctx(user="u-2"), asset_id,
                                                     condition="FAIR")
        assert back.success, back.message
        asset = SqliteAssetRepository(conn).get(asset_id)
        assert asset.status.value == "AVAILABLE" and asset.responsible_employee_id is None
        assert asset.condition.value == "FAIR"

        luis = employee(conn, b, name="Luis")
        assert _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id, employee_id=luis).success
        history = SqliteAssetAssignmentRepository(conn).list_by_asset(asset_id)
        assert [h.employee_id for h in history] == [ana, luis]
        assert history[0].returned_at is not None and history[0].condition_at_return == "FAIR"
        returned_by = conn.execute("SELECT returned_by FROM asset_assignments WHERE id=?",
                                   (history[0].id,)).fetchone()[0]
        assert returned_by == "u-2"
        events = [r[0] for r in conn.execute(
            "SELECT event_name FROM asset_outbox WHERE event_name LIKE 'ASSET_%ED'"
            " AND event_name IN (?,?) ORDER BY rowid",
            (AssetEvents.ASSET_ASSIGNED, AssetEvents.ASSET_RETURNED))]
        assert events == [AssetEvents.ASSET_ASSIGNED, AssetEvents.ASSET_RETURNED,
                          AssetEvents.ASSET_ASSIGNED]
        assert count(conn, "SELECT COUNT(*) FROM asset_audit_log WHERE entity_type='ASSIGNMENT'") == 3

    def test_database_rejects_second_active_assignment(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        repo = SqliteAssetAssignmentRepository(conn)
        repo.save(AssetAssignment.create(asset_id, AssetAssignmentType.CUSTODY, b, new_uuid(),
                                         user_id="u-1"))
        with pytest.raises(AssetAssignmentConflictError):
            repo.save(AssetAssignment.create(asset_id, AssetAssignmentType.CUSTODY, b,
                                             new_uuid(), user_id="u-2"))

    def test_assigned_asset_cannot_be_assigned_again(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        ana, luis = employee(conn, b), employee(conn, b, name="Luis")
        assert _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id, employee_id=ana).success
        second = _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id, employee_id=luis)
        assert not second.success and second.error_code == "INVALID"
        assert count(conn, "SELECT COUNT(*) FROM asset_assignments") == 1

    def test_unknown_or_inactive_employee_is_rejected(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        inactive = employee(conn, b, active=False)
        for employee_id in (new_uuid(), inactive):
            result = _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id,
                                                           employee_id=employee_id)
            assert not result.success
        assert count(conn, "SELECT COUNT(*) FROM asset_assignments") == 0

    def test_without_hr_lookup_employee_cannot_be_validated(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        result = build(conn, AssignAssetUseCase).execute(ctx(), asset_id,
                                                         employee_id=employee(conn, b))
        assert not result.success

    def test_denied_without_permission_and_double_submit(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        ana = employee(conn, b)
        denied = _uc(conn, AssignAssetUseCase, checker=Checker({AssetPermissions.RETURN}))
        assert denied.execute(ctx(), asset_id, employee_id=ana).error_code == "PERMISSION_DENIED"
        op = new_uuid()
        first = _uc(conn, AssignAssetUseCase).execute(ctx(op=op), asset_id, employee_id=ana)
        again = _uc(conn, AssignAssetUseCase).execute(ctx(op=op), asset_id, employee_id=ana)
        assert first.success and again.data.get("replayed") is True
        assert count(conn, "SELECT COUNT(*) FROM asset_assignments") == 1


class TestLoans:
    def test_loan_and_return(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        ana = employee(conn, b)
        due = date.today() + timedelta(days=3)
        loan = _uc(conn, LoanAssetUseCase).execute(ctx(), asset_id, borrower_employee_id=ana,
                                                   expected_return_at=due)
        assert loan.success, loan.message
        assert SqliteAssetRepository(conn).get(asset_id).status.value == "LOANED"
        # Prestado: no se puede asignar ni volver a prestar.
        assert not _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id, employee_id=ana).success
        assert not _uc(conn, LoanAssetUseCase).execute(
            ctx(), asset_id, borrower_employee_id=ana, expected_return_at=due).success
        back = _uc(conn, ReturnLoanedAssetUseCase).execute(ctx(), asset_id, condition_in="GOOD")
        assert back.success, back.message
        stored = SqliteAssetLoanRepository(conn).get(loan.entity_id)
        assert stored.returned_at and stored.condition_in == "GOOD"
        assert stored.authorized_by == "u-1"
        assert SqliteAssetRepository(conn).get(asset_id).status.value == "AVAILABLE"

    def test_past_return_date_rejected(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        result = _uc(conn, LoanAssetUseCase).execute(
            ctx(), asset_id, borrower_employee_id=employee(conn, b),
            expected_return_at=date.today() - timedelta(days=1))
        assert not result.success

    def test_overdue_loans_are_listed(self, conn):
        b = branch(conn)
        asset_id = create_available_asset(conn, b)
        ana = employee(conn, b)
        assert _uc(conn, LoanAssetUseCase).execute(
            ctx(), asset_id, borrower_employee_id=ana, expected_return_at=date.today()).success
        loans = SqliteAssetLoanRepository(conn)
        assert loans.list_overdue(as_of=date.today() + timedelta(days=1))
        assert not loans.list_overdue(as_of=date.today())


class TestQuery:
    def test_who_has_each_asset_with_scope(self, conn):
        b, other = branch(conn), branch(conn)
        asset_id = create_available_asset(conn, b)
        ana = employee(conn, b, name="Ana")
        assert _uc(conn, AssignAssetUseCase).execute(ctx(), asset_id, employee_id=ana).success
        service = AssetCustodyQueryService(
            SqliteAssetRepository(conn), SqliteAssetAssignmentRepository(conn),
            SqliteAssetLoanRepository(conn), names=SqliteAssetDisplayNames(conn),
            employees=HrEmployeeLookup(conn))
        rows = service.active_custody(scope=AssetDataScope(level=AssetScopeLevel.COMPANY))
        assert len(rows) == 1 and rows[0].holder_name.startswith("Ana López")
        assert rows[0].asset_id == asset_id
        outside = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=(other,))
        assert service.active_custody(scope=outside) == []
        assert len(service.history(asset_id, scope=AssetDataScope(
            level=AssetScopeLevel.COMPANY))) == 1
        assert any(e[0] == ana for e in service.search_employees("Ana"))


def test_migration_496_registered(conn):
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='ux_asset_assignments_active'"
                        ).fetchone()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO asset_assignments (id, asset_id, assignment_type, branch_id,"
                     " operation_id, assigned_at) VALUES (?,?,?,?,?,?)",
                     (new_uuid(), new_uuid(), "CUSTODY", "b", new_uuid(), "x"))
