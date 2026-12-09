"""Maintenance UI (ASSET-19, rehecha en SDLC-ASSET-018).

``presenter.work_orders()`` sigue delegando al servicio de órdenes abiertas.
El tablero y la agenda ya no son vistas de solo lectura: el tablero tiene
Kanban, Tabla y Calendario; mover una tarjeta llama al caso de uso por el
presentador (nunca cambia el estado sólo en la UI) y la agenda pinta el rango
y los indicadores de §96 que calcula el backend.
"""

import os
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)
QApplication = QtWidgets.QApplication

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.dto import MaintenanceWorkOrderSummaryDTO
from backend.application.assets.queries.maintenance_query_service import WorkOrderRowDTO
from backend.application.assets.result import AssetResult
from backend.domain.assets.enums import AssetCriticality, MaintenanceWorkOrderStatus
from frontend.desktop.modules.assets.assets_presenter import AssetsPresenter
from frontend.desktop.modules.assets.pages import work_orders_board_page
from frontend.desktop.modules.assets.pages.maintenance_agenda_page import MaintenanceAgendaPage
from frontend.desktop.modules.assets.pages.work_orders_board_page import WorkOrdersBoardPage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class _FakeSession:
    user_id = "u1"
    sucursal_id = "br-1"

    def __init__(self, granted=None):
        self.granted = granted

    def tiene_permiso(self, permission: str) -> bool:
        return self.granted is None or permission in self.granted


def _wo(wo_id, status, scheduled_at=None):
    return MaintenanceWorkOrderSummaryDTO(
        id=wo_id, work_order_number=f"WO-{wo_id}", asset_id="asset-1", status=status,
        priority=AssetCriticality.MEDIUM, scheduled_at=scheduled_at)


def _row(wo_id, status, due=None, indicator=None, label=""):
    return WorkOrderRowDTO(
        id=wo_id, work_order_number=f"OT-{wo_id}", asset_id="a1", asset_number="ACT-1",
        asset_name="Cámara fría", maintenance_type_label="Correctivo", status=status,
        status_label=status, priority_label="Media", due_date=due, assigned_name="—",
        indicator=indicator, indicator_label=label)


class _Maintenance:
    def __init__(self, rows=(), *, fail=False):
        self.rows = list(rows)
        self.fail = fail
        self.agenda_calls = []

    def board(self, *, scope, branch_id=None):
        if self.fail:
            raise RuntimeError("boom")
        return self.rows

    def agenda(self, *, scope, view, anchor):
        self.agenda_calls.append((view, anchor))
        return self.rows


class _Commands:
    def __init__(self):
        self.calls = []

    def use_case(self, name):
        commands = self

        class _UseCase:
            def execute(self, context, *args, **kwargs):
                commands.calls.append((name, args, kwargs))
                return AssetResult.ok("listo", entity_id="x")

        return _UseCase()


def _presenter(service, *, commands=None, granted=None):
    return AssetsPresenter(session_context=_FakeSession(granted),
                           query_services={"maintenance": service}, commands=commands)


class TestAssetsPresenterWorkOrders:
    def test_work_orders_empty_when_unwired(self):
        presenter = AssetsPresenter(session_context=_FakeSession())
        assert presenter.work_orders() == []
        assert presenter.maintenance_board() == []

    def test_work_orders_delegates_to_query_service(self):
        class _FakeWOService:
            def list_all_open(self, *, branch_id, scope=None):
                assert branch_id == "br-1"
                return [_wo("1", "REQUESTED")]

        presenter = AssetsPresenter(
            session_context=_FakeSession(), query_services={"work_orders": _FakeWOService()})
        results = presenter.work_orders()
        assert len(results) == 1
        assert results[0].id == "1"


class TestWorkOrdersBoardPage:
    def test_reload_groups_by_status_in_board_and_table(self, app):
        page = WorkOrdersBoardPage(_presenter(_Maintenance(
            [_row("1", "REQUESTED"), _row("2", "IN_PROGRESS"), _row("3", "REQUESTED")])))
        page.reload()
        assert page._loaded is True
        assert page._columns[MaintenanceWorkOrderStatus.REQUESTED]._cards_layout.count() == 2
        assert page.table.rowCount() == 3
        assert [page.tabs.tabText(i) for i in range(page.tabs.count())] == [
            "Tablero", "Tabla", "Calendario"]

    def test_reload_shows_empty_state(self, app):
        page = WorkOrdersBoardPage(_presenter(_Maintenance()))
        page.reload()
        assert not page._empty.isHidden()

    def test_reload_shows_error_state_on_exception(self, app):
        page = WorkOrdersBoardPage(_presenter(_Maintenance(fail=True)))
        page.reload()
        assert page._loaded is False
        assert not page._status.isHidden()

    def test_moving_a_card_calls_the_use_case(self, app):
        commands = _Commands()
        page = WorkOrdersBoardPage(_presenter(_Maintenance([_row("1", "ASSIGNED")]),
                                              commands=commands))
        page.reload()
        page.move_to("1", "IN_PROGRESS")
        page.move_to("1", "WAITING_PROVIDER")
        assert [(n, a, k) for n, a, k in commands.calls] == [
            ("start_work_order", ("1",), {}),
            ("pause_work_order", ("1",), {"waiting_for": "PROVIDER"})]

    def test_moving_to_same_column_or_unmapped_column_does_nothing(self, app, monkeypatch):
        commands = _Commands()
        page = WorkOrdersBoardPage(_presenter(_Maintenance([_row("1", "REQUESTED")]),
                                              commands=commands))
        page.reload()
        shown = []
        monkeypatch.setattr(work_orders_board_page.MessageDialog, "information",
                            staticmethod(lambda *a, **k: shown.append(a)))
        page.move_to("1", "REQUESTED")
        page.move_to("1", "SOMETHING_ELSE")
        assert commands.calls == [] and len(shown) == 1

    def test_rejected_step_keeps_card_and_explains(self, app, monkeypatch):
        class _Rejecting(_Commands):
            def use_case(self, name):
                class _UseCase:
                    def execute(self, context, *args, **kwargs):
                        return AssetResult.fail("Quien solicitó no aprueba",
                                                "SEGREGATION_OF_DUTIES")
                return _UseCase()

        page = WorkOrdersBoardPage(_presenter(_Maintenance([_row("1", "REQUESTED")]),
                                              commands=_Rejecting()))
        page.reload()
        warned = []
        monkeypatch.setattr(work_orders_board_page.MessageDialog, "warning",
                            staticmethod(lambda *a, **k: warned.append(a[2])))
        page.move_to("1", "APPROVED")
        assert warned == ["Quien solicitó no aprueba"]
        assert page._columns[MaintenanceWorkOrderStatus.REQUESTED]._cards_layout.count() == 1

    def test_buttons_follow_permissions(self, app):
        page = WorkOrdersBoardPage(_presenter(
            _Maintenance(), granted={AssetPermissions.WORK_ORDER_VIEW}))
        assert page.new_button.isHidden() and page.reading_button.isHidden()
        assert all(b.isHidden() for b in page.table_buttons.values())


class TestMaintenanceAgendaPage:
    def test_reload_shows_backend_rows_with_indicator(self, app):
        service = _Maintenance([_row("1", "REQUESTED", due="2026-12-01", indicator="OVERDUE",
                                     label="Vencido")])
        page = MaintenanceAgendaPage(_presenter(service))
        page.reload()
        assert page._table.rowCount() == 1
        assert page._table.item(0, 5).text() == "Vencido"
        assert service.agenda_calls[-1][0] == "WEEK"

    def test_view_and_navigation_ask_the_backend(self, app):
        service = _Maintenance()
        page = MaintenanceAgendaPage(_presenter(service))
        page.agenda.set_anchor(date(2026, 12, 8))
        page.agenda.view.setCurrentIndex(2)            # Mes
        page.agenda._shift(1)
        view, anchor = service.agenda_calls[-1]
        assert view == "MONTH" and anchor == date(2027, 1, 1)

    def test_reload_shows_empty_state(self, app):
        page = MaintenanceAgendaPage(_presenter(_Maintenance()))
        page.reload()
        assert not page._empty.isHidden()
        assert page._table.isHidden()
