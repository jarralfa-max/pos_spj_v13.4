"""SDLC-ASSET-005 — una ruta de Activos sólo se ve con su ``required_permission``.

Antes ``visible_routes`` filtraba sólo por la capacidad del grupo: con
``ACTIVOS.ver`` se veían «Alta de activo» (pide ``ACTIVOS.crear``),
Categorías, Ubicaciones, Custodia, Responsables y Etiquetas.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from backend.application.assets.permissions import AssetPermissions
from frontend.desktop.modules.assets.assets_presenter import AssetsPresenter
from frontend.desktop.modules.assets.assets_routes import ASSET_ROUTES, visible_routes

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _Session:
    user_id = "u1"
    sucursal_id = "br-1"

    def __init__(self, allowed):
        self._allowed = set(allowed)

    def tiene_permiso(self, permission: str) -> bool:
        return permission in self._allowed


_VIEW_ONLY = {AssetPermissions.VIEW}
_EXPECTED_VIEW_ONLY = {r.route_id for r in ASSET_ROUTES
                       if r.required_permission == AssetPermissions.VIEW}


def test_view_only_user_sees_only_routes_that_require_view():
    presenter = AssetsPresenter(session_context=_Session(_VIEW_ONLY))
    visible = {r.route_id for r in visible_routes(presenter.capabilities(), presenter.can)}
    assert visible == _EXPECTED_VIEW_ONLY == {"assets.directory", "assets.detail"}


@pytest.mark.parametrize("route", ASSET_ROUTES, ids=lambda r: r.route_id)
def test_each_route_follows_its_own_permission_for_a_view_only_user(route):
    presenter = AssetsPresenter(session_context=_Session(_VIEW_ONLY))
    shown = route in visible_routes(presenter.capabilities(), presenter.can)
    assert shown is (route.required_permission in _VIEW_ONLY), route.route_id


def test_group_capability_still_required_on_top_of_route_permission():
    # Tiene el permiso de la ruta «Alta» pero no el del módulo: nada se ve.
    presenter = AssetsPresenter(session_context=_Session({AssetPermissions.CREATE}))
    assert visible_routes(presenter.capabilities(), presenter.can) == ()


def test_workspace_menu_hides_routes_without_their_permission(app):
    from frontend.desktop.modules.assets.assets_workspace import AssetsWorkspace

    presenter = AssetsPresenter(session_context=_Session(_VIEW_ONLY))
    workspace = AssetsWorkspace(presenter)
    assert set(workspace._route_index_by_id) == _EXPECTED_VIEW_ONLY
