from frontend.desktop.shell.sidebar.sidebar_item_view_model import SidebarItemViewModel
from frontend.desktop.shell.sidebar.sidebar_search import filter_sidebar_items


def _vm(item_id, label, group="", keywords=()) -> SidebarItemViewModel:
    return SidebarItemViewModel(
        item_id=item_id, route_id=f"{item_id}.route", label=label, icon="icon",
        group=group, order=0, badge_count=None, is_active=False, keywords=keywords,
    )


def test_empty_query_returns_all_items():
    items = (_vm("a", "Ventas"), _vm("b", "Inventario"))
    assert filter_sidebar_items(items, "") == items


def test_whitespace_only_query_returns_all_items():
    items = (_vm("a", "Ventas"),)
    assert filter_sidebar_items(items, "   ") == items


def test_matches_label_case_insensitively():
    items = (_vm("a", "Ventas"), _vm("b", "Inventario"))
    result = filter_sidebar_items(items, "VENTAS")
    assert [i.item_id for i in result] == ["a"]


def test_matches_label_substring():
    items = (_vm("a", "Punto de Venta"),)
    result = filter_sidebar_items(items, "venta")
    assert [i.item_id for i in result] == ["a"]


def test_group_name_is_not_matched_sdlc_ui_012():
    """SDLC-UI-012: el grupo no participa; antes «o» u «ope» mostraba todo."""
    items = (_vm("a", "Punto de Venta", group="operacion"), _vm("b", "Inventario", group="operacion"))
    assert filter_sidebar_items(items, "ope") == ()
    assert [i.item_id for i in filter_sidebar_items(items, "o")] == ["a", "b"]  # por etiqueta
    assert [i.item_id for i in filter_sidebar_items(items, "punto")] == ["a"]


def test_matches_synonyms_sdlc_ui_012():
    items = (
        _vm("a", "Recursos Humanos", group="Administración", keywords=("RRHH", "nómina")),
        _vm("b", "Inteligencia de Negocios", group="Administración", keywords=("BI", "Reportes")),
    )
    assert [i.item_id for i in filter_sidebar_items(items, "rrhh")] == ["a"]
    assert [i.item_id for i in filter_sidebar_items(items, "reportes")] == ["b"]
    assert filter_sidebar_items(items, "administ") == ()


def test_no_match_returns_empty_tuple():
    items = (_vm("a", "Ventas"),)
    assert filter_sidebar_items(items, "zzz") == ()
