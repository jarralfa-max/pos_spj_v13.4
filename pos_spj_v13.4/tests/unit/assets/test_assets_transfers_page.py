"""SDLC-ASSET-015 — pantalla de transferencias.

La página sólo presenta: cada paso llama al caso de uso por el presentador,
rechazar/cancelar piden motivo y los botones siguen el permiso de la acción.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)
QApplication = QtWidgets.QApplication

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.queries.transfer_query_service import TransferRowDTO
from backend.application.assets.result import AssetResult
from frontend.desktop.modules.assets.assets_presenter import AssetsPresenter
from frontend.desktop.modules.assets.pages import asset_transfers_page
from frontend.desktop.modules.assets.pages.asset_transfers_page import AssetTransfersPage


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


class _Transfers:
    def list_recent(self, *, scope, open_only=False):
        return [TransferRowDTO("tr-1", "a1", "ACT-1", "Laptop", "Centro", "Norte",
                               "IN_TRANSIT", "En tránsito", "Ana", "2026-12-01")]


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
                           query_services={"transfers": _Transfers()}, commands=commands)


def test_transfer_rows_are_shown(app):
    page = AssetTransfersPage(_presenter())
    page.reload()
    assert page._table.rowCount() == 1


def test_receive_calls_use_case_with_new_operation(app):
    commands = _Commands()
    page = AssetTransfersPage(_presenter(commands=commands))
    page.reload()
    page._table.selectRow(0)
    page._step("receive_transfer", "Recibir", False)
    name, context, args, kwargs = commands.calls[0]
    assert name == "receive_transfer" and args == ("tr-1",)
    assert context.user_id == "u1" and context.operation_id


def test_reject_asks_reason(app, monkeypatch):
    commands = _Commands()
    page = AssetTransfersPage(_presenter(commands=commands))
    page.reload()
    page._table.selectRow(0)
    monkeypatch.setattr(asset_transfers_page.FormDialog, "get_text",
                        staticmethod(lambda *a, **k: ("Llegó dañado", True)))
    page._step("reject_transfer", "Rechazar", True)
    name, context, _args, _kwargs = commands.calls[0]
    assert name == "reject_transfer" and context.reason == "Llegó dañado"


def test_buttons_follow_permissions(app):
    page = AssetTransfersPage(_presenter(granted={AssetPermissions.TRANSFER_VIEW}))
    assert page.request_button.isHidden()
    assert all(button.isHidden() for button in page.step_buttons.values())
