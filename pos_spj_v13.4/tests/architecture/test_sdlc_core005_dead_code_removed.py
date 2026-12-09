"""SDLC-CORE-005: el código muerto y los cascarones retirados no vuelven.

Cada archivo se borró con evidencia de cero importadores en `backend/`,
`frontend/`, `whatsapp_service/` y `tests/` (ver `docs/sdlc/lotes/lote-29.md`).
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2]
REPO = PKG.parent

RETIRADOS = (
    # cascarones sin llamador (el CancelSaleUseCase real vive en application/sales)
    "backend/application/use_cases/cancel_sale_use_case.py",
    "backend/application/use_cases/execute_monthly_closing_use_case.py",
    "backend/application/use_cases/create_delivery_order_use_case.py",
    # liquidación de repartidor legacy (UPDATE delivery_orders, float, sin llamador)
    "backend/application/use_cases/settle_delivery_driver_use_case.py",
    "backend/application/queries/driver_settlement_query_service.py",
    # consultas de reparto sólo reexportadas
    "backend/application/queries/delivery_query_service.py",
    "backend/application/queries/driver_query_service.py",
)


@pytest.mark.parametrize("ruta", RETIRADOS)
def test_el_cascaron_retirado_no_vuelve(ruta):
    assert not (PKG / ruta).exists(), f"{ruta} volvió"


def test_create_hr_view_legacy_no_vuelve():
    texto = (PKG / "frontend/desktop/modules/hr/hr_routes.py").read_text(encoding="utf-8")
    assert "def create_hr_view" not in texto


def test_el_bridge_no_tiene_metodos_sombreados_ni_impl_sin_llamador():
    ruta = REPO / "whatsapp_service" / "erp" / "bridge.py"
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    clase = next(n for n in arbol.body if isinstance(n, ast.ClassDef) and n.name == "ERPBridge")
    nombres = [n.name for n in clase.body if isinstance(n, ast.FunctionDef)]
    repetidos = sorted({n for n in nombres if nombres.count(n) > 1})
    assert not repetidos, f"métodos definidos dos veces (el primero queda muerto): {repetidos}"
    for muerto in ("_registrar_anticipo_impl", "_confirmar_pago_anticipo_impl",
                   "_programar_delivery_impl"):
        assert muerto not in nombres, f"{muerto}: lo hace el gateway, sin llamador"


def test_bi_no_cita_ventanas_legacy_inexistentes():
    texto = (PKG / "frontend/desktop/modules/business_intelligence/shell_registration.py"
             ).read_text(encoding="utf-8")
    for legado in ("MenuLateral", "MainWindow"):
        assert legado not in texto, f"el docstring cita {legado}, que ya no existe"
