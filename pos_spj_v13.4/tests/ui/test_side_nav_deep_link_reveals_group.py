"""SDLC-UI-017: un enlace profundo nunca deja oculta la fila de su página.

Cinco módulos (Finanzas, RRHH, Compras, Clientes/CRM, Fidelidad) y Activos
llevaban a una página con `setCurrentRow(row)`. Si el grupo de esa fila estaba
colapsado, la página cambiaba pero su fila seguía oculta: el usuario no veía
dónde estaba. `SideNav.setCurrentRow` ahora expande el grupo, igual que
`select()`, así que cualquier llamada —también las futuras— la revela.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from frontend.desktop.components.icons import Icons
from frontend.desktop.components.side_nav import SideNav

_ROOT = Path(__file__).resolve().parents[2]

#: Métodos de enlace profundo que posicionan el menú del módulo con setCurrentRow.
_DEEP_LINKS = (
    ("frontend/desktop/modules/finance/finance_view.py", "_nav"),
    ("frontend/desktop/modules/hr/hr_view.py", "_nav"),
    ("frontend/desktop/modules/purchasing/purchasing_module_shell.py", "sidebar"),
    ("frontend/desktop/modules/customers_crm/customers_crm_workspace.py", "_nav"),
    ("frontend/desktop/modules/fidelidad/fidelidad_workspace.py", "_nav"),
    ("frontend/desktop/modules/assets/assets_workspace.py", "_nav"),
)


def _nav_with_collapsed_group() -> SideNav:
    nav = SideNav()
    nav.add_group("Operación", Icons.HOME)
    nav.add_section("Resumen", Icons.HOME)
    nav.add_group("Tesorería", Icons.FINANCE)
    nav.add_section("Bancos", Icons.FINANCE)
    nav.add_section("Caja chica", Icons.CASH)
    nav.toggle_group(2)  # el usuario colapsa «Tesorería»
    assert nav.item(3).isHidden() and nav.item(4).isHidden()
    return nav


def test_set_current_row_into_a_collapsed_group_reveals_the_row(qt_font_resources):
    nav = _nav_with_collapsed_group()
    navegadas: list[int] = []
    nav.navigated.connect(navegadas.append)

    nav.setCurrentRow(4)

    assert nav.currentRow() == 4
    assert not nav.item(4).isHidden()
    assert not nav.item(3).isHidden()
    assert navegadas == [4]


def test_select_still_reveals_the_row(qt_font_resources):
    nav = _nav_with_collapsed_group()
    nav.select(3)
    assert nav.currentRow() == 3 and not nav.item(3).isHidden()


def test_set_current_row_on_an_ungrouped_or_invalid_row_does_not_fail(qt_font_resources):
    nav = SideNav()
    nav.add_section("Única", Icons.HOME)
    nav.setCurrentRow(0)
    assert nav.currentRow() == 0
    nav.setCurrentRow(-1)
    nav.setCurrentRow(99)


@pytest.mark.parametrize("relative,attribute", _DEEP_LINKS)
def test_deep_link_navigation_uses_a_side_nav(relative, attribute):
    """Guardia: el menú que posicionan esos enlaces es un `SideNav`; si alguien lo
    cambia por un `QListWidget` simple, el grupo dejaría de expandirse."""
    source = (_ROOT / relative).read_text(encoding="utf-8")
    assert re.search(rf"self\.{attribute}\s*=\s*SideNav\(", source), relative
    assert f"self.{attribute}.setCurrentRow(" in source, relative
