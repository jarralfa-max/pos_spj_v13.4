"""SDLC-ASSET-014 — pantallas de custodia y préstamos.

La página sólo presenta: devolver llama al caso de uso por el presentador y
los botones siguen el permiso de la acción.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)
QApplication = QtWidgets.QApplication

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.custody_query_service import CustodyRowDTO
from backend.application.assets.result import AssetResult
from frontend.desktop.modules.assets.assets_presenter import AssetsPresenter
from frontend.desktop.modules.assets.pages import asset_custody_page
from frontend.desktop.modules.assets.pages.asset_custody_page import AssetCustodyPage


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class _Session:
    user_id = "u1"
    sucursal_id = "br-1"

    def __init__(self, granted=None):
        self.granted = granted

    def tiene_permiso(self, code):
        return self.granted is None or code in self.granted


class _Custody:
    def active_custody(self, *, scope):
        return [CustodyRowDTO("as-1", "CUSTODY", "a1", "ACT-1", "Laptop", "Ana", "Centro",
                              "2026-12-01")]

    def active_loans(self, *, scope):
        return [CustodyRowDTO("ln-1", "LOAN", "a2", "ACT-2", "Taladro", "Luis", "Centro",
                              "2026-12-01", expected_return_at="2026-12-02", overdue=True)]


class _Commands:
    def __init__(self):
        self.calls = []

    def use_case(self, name):
        commands = self

        class _UseCase:
            def execute(self, context, *args, **kwargs):
                commands.calls.append((name, context, args, kwargs))
                return AssetResult.ok("listo", entity_id="x")

        return _UseCase()


def _presenter(granted=None, commands=None):
    return AssetsPresenter(session_context=_Session(granted),
                           query_services={"custody": _Custody()}, commands=commands)


def test_custody_rows_are_shown(app):
    page = AssetCustodyPage(_presenter())
    page.reload()
    assert page._table.rowCount() == 1


def test_loans_show_overdue(app):
    page = AssetCustodyPage(_presenter(), loans=True)
    page.reload()
    assert page._table.rowCount() == 1


def test_return_calls_use_case_with_new_operation(app, monkeypatch):
    commands = _Commands()
    page = AssetCustodyPage(_presenter(commands=commands))
    page.reload()
    page._table.selectRow(0)
    monkeypatch.setattr(asset_custody_page.FormDialog, "get_item",
                        staticmethod(lambda *a, **k: ("Bueno", True)))
    page._return_selected()
    name, context, args, kwargs = commands.calls[0]
    assert name == "return_asset" and args == ("a1",) and kwargs == {"condition": "GOOD"}
    assert context.user_id == "u1" and context.operation_id


def test_buttons_follow_permissions(app):
    page = AssetCustodyPage(_presenter(granted={AssetPermissions.CUSTODY_VIEW}))
    assert page.new_button.isHidden() and page.return_button.isHidden()


def test_without_commands_action_fails_with_message():
    result = _presenter().run_command("assign_asset", "a1", employee_id="e1")
    assert not result.success and result.error_code == "UNAVAILABLE"
