"""ASSET-1 (§89-90, §109-110) — Activos UI uses only the canonical Design System.

SDLC-ASSET-002: la prueba de «sanidad» comparaba una constante consigo misma.
Ahora exige que cada página de Activos importe sus piezas visuales de la
biblioteca canónica (``frontend.desktop.components``) y que la raíz escaneada
tenga páginas.
"""

from __future__ import annotations

import ast

from tests.architecture.assets_guardrails import ASSET_UI_ROOT, asset_source_text, relative

_FORBIDDEN_LEGACY_IMPORTS = (
    "modulos.ui_components",
    "modulos.design_tokens",
    "modulos.spj_styles",
)
_CANONICAL_COMPONENTS = "frontend.desktop.components"


def test_assets_ui_does_not_use_legacy_component_libraries():
    source = asset_source_text((ASSET_UI_ROOT,))
    offenders = [tok for tok in _FORBIDDEN_LEGACY_IMPORTS if tok in source]
    assert not offenders, (
        "La UI de Activos importa librerías de componentes legacy "
        f"(usar frontend/desktop/design_system/): {offenders}"
    )


def _imports_canonical_components(path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module \
                and node.module.startswith(_CANONICAL_COMPONENTS):
            return True
    return False


def test_every_assets_page_uses_canonical_components():
    pages = [p for p in (ASSET_UI_ROOT / "pages").glob("*.py") if p.name != "__init__.py"]
    assert pages, f"{relative(ASSET_UI_ROOT)}/pages no tiene páginas: la guardia no revisa nada"
    offenders = [relative(page) for page in pages if not _imports_canonical_components(page)]
    assert not offenders, (
        f"Páginas de Activos sin componentes de {_CANONICAL_COMPONENTS}: {offenders}")
