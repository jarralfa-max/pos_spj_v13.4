"""SDLC-ASSET-018 — consultas del tablero y la agenda de mantenimiento sobre SQLite real.

El backend decide el indicador de §96 de cada orden (vencido, hoy, próximo,
bloqueado, esperando proveedor) y el rango de la agenda (día, semana, mes); el
tablero incluye las completadas que esperan cierre; todo con alcance y sin
UUIDs en pantalla. Además, el tablero compuesto por el shell queda conectado.
"""

from __future__ import annotations

from datetime import date

import pytest

from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup
from backend.application.assets.integrations.procurement_supplier_lookup import (
    ProcurementSupplierLookup,
)
from backend.application.assets.queries.composition import build_asset_query_services
from backend.application.assets.queries.maintenance_query_service import (
    INDICATOR_BLOCKED,
    INDICATOR_OVERDUE,
    INDICATOR_TODAY,
    INDICATOR_UPCOMING,
    INDICATOR_WAITING_PROVIDER,
    agenda_range,
)
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import (
    ApproveMaintenanceWorkOrderUseCase,
    AssignMaintenanceWorkOrderUseCase,
    CompleteMaintenanceWorkOrderUseCase,
    CreateCorrectiveWorkOrderUseCase,
    PauseMaintenanceWorkOrderUseCase,
    StartMaintenanceWorkOrderUseCase,
)
from tests.integration._assets_harness import (
    branch,
    build,
    copy_of,
    create_available_asset,
    ctx,
    employee,
    migrated_connection,
)

TODAY = date(2026, 12, 8)
COMPANY = AssetDataScope(level=AssetScopeLevel.COMPANY)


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


def _uc(conn, cls):
    return build(conn, cls, employee_lookup=HrEmployeeLookup(conn),
                 supplier_lookup=ProcurementSupplierLookup(conn))


def _order(conn, asset_id, *, due: str | None = None, steps=(), tech=None) -> str:
    wo_id = _uc(conn, CreateCorrectiveWorkOrderUseCase).execute(
        ctx(user="u-req"), asset_id, reported_issue="Falla").entity_id
    flow = {
        "approve": (ApproveMaintenanceWorkOrderUseCase, {}),
        "assign": (AssignMaintenanceWorkOrderUseCase,
                   {"employee_id": tech, "scheduled_at": due}),
        "start": (StartMaintenanceWorkOrderUseCase, {}),
        "wait_parts": (PauseMaintenanceWorkOrderUseCase, {"waiting_for": "PARTS"}),
        "wait_provider": (PauseMaintenanceWorkOrderUseCase, {"waiting_for": "PROVIDER"}),
        "complete": (CompleteMaintenanceWorkOrderUseCase, {"resolution": "Listo"}),
    }
    for step in steps:
        cls, kwargs = flow[step]
        result = _uc(conn, cls).execute(ctx(user="u-boss"), wo_id, **kwargs)
        assert result.success, (step, result.message)
    return wo_id


def _service(conn):
    return build_asset_query_services(conn)["maintenance"]


def test_indicators_follow_section_96(conn):
    b = branch(conn)
    asset_id = create_available_asset(conn, b)
    tech = employee(conn, b)
    assigned = ("approve", "assign")
    ids = {
        INDICATOR_OVERDUE: _order(conn, asset_id, due="2026-12-01", steps=assigned, tech=tech),
        INDICATOR_TODAY: _order(conn, asset_id, due="2026-12-08", steps=assigned, tech=tech),
        INDICATOR_UPCOMING: _order(conn, asset_id, due="2026-12-12", steps=assigned, tech=tech),
        INDICATOR_BLOCKED: _order(conn, asset_id, due="2026-12-01",
                                  steps=assigned + ("start", "wait_parts"), tech=tech),
        INDICATOR_WAITING_PROVIDER: _order(conn, asset_id, due="2026-12-01",
                                           steps=assigned + ("start", "wait_provider"),
                                           tech=tech),
    }
    far = _order(conn, asset_id, due="2027-03-01", steps=assigned, tech=tech)
    done = _order(conn, asset_id, due="2026-12-01", steps=assigned + ("start", "complete"),
                  tech=tech)
    rows = {r.id: r for r in _service(conn).board(scope=COMPANY, today=TODAY)}
    for expected, wo_id in ids.items():
        assert rows[wo_id].indicator == expected, expected
    assert rows[far].indicator is None
    assert rows[done].status == "COMPLETED" and rows[done].indicator is None
    assert rows[done].assigned_name != "—" and tech not in rows[done].assigned_name
    assert rows[done].asset_number.startswith("ACT")


def test_agenda_ranges_and_filters(conn):
    b = branch(conn)
    asset_id = create_available_asset(conn, b)
    tech = employee(conn, b)
    in_week = _order(conn, asset_id, due="2026-12-09", steps=("approve", "assign"), tech=tech)
    next_month = _order(conn, asset_id, due="2027-01-04", steps=("approve", "assign"),
                        tech=tech)
    service = _service(conn)
    week = [r.id for r in service.agenda(scope=COMPANY, view="WEEK", anchor=TODAY, today=TODAY)]
    month = [r.id for r in service.agenda(scope=COMPANY, view="MONTH", anchor=TODAY,
                                          today=TODAY)]
    day = service.agenda(scope=COMPANY, view="DAY", anchor=date(2027, 1, 4), today=TODAY)
    assert week == [in_week] and month == [in_week] and [r.id for r in day] == [next_month]
    assert agenda_range("WEEK", TODAY) == (date(2026, 12, 7), date(2026, 12, 13))
    assert agenda_range("MONTH", date(2027, 2, 10)) == (date(2027, 2, 1), date(2027, 2, 28))


def test_board_respects_scope(conn):
    b, other = branch(conn), branch(conn)
    asset_id = create_available_asset(conn, b)
    _order(conn, asset_id)
    far = AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=(other,))
    assert _service(conn).board(scope=far, today=TODAY) == []
    assert len(_service(conn).board(scope=COMPANY, today=TODAY)) == 1


def test_form_options(conn):
    b = branch(conn)
    asset_id = create_available_asset(conn, b)
    employee(conn, b, name="Luis")
    service = _service(conn)
    assets = service.work_order_assets(scope=COMPANY)
    assert [a for a, _ in assets] == [asset_id] and "·" in assets[0][1]
    assert any("Luis" in name for _, name in service.technicians("Luis"))
