"""Guardas de la auditoría de Ventas cebf67a (2026-10-15).

* V07 — una sola ruta para completar una venta: `CheckoutSaleUseCase`. Había
  un `CompleteSaleUseCase` que completaba con sólo el total (sin inventario,
  Caja, folio ni costo); se eliminó y no debe volver.
* V05 — ningún caso de uso de Ventas carga una venta por id sin pasar por el
  alcance de sucursal (`_SalesBaseUseCase._load_sale`).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALES_APP = ROOT / "backend" / "application" / "sales"


def _sources():
    for path in SALES_APP.rglob("*.py"):
        yield path, path.read_text(encoding="utf-8")


def test_only_the_canonical_checkout_completes_a_sale():
    offenders = []
    for path, text in _sources():
        if re.search(r"^class CompleteSaleUseCase\b", text, re.M):
            offenders.append(f"{path.relative_to(ROOT)} define CompleteSaleUseCase")
        if re.search(r"\bsale\.complete\(\)", text) and path.name != "checkout_use_cases.py":
            offenders.append(f"{path.relative_to(ROOT)} llama sale.complete()")
    assert not offenders, offenders


#: Casos de uso que cargan la venta sin `_load_sale`, cada uno con su motivo y
#: el número EXACTO de llamadas `uow.sales.get(` que se le toleran (una nueva
#: en el mismo archivo vuelve a fallar).
NAMED_EXCEPTIONS: dict[str, tuple[int, str]] = {
    # SDLC-SALES-004 (lote 25, integración ronda 4): barrido de fondo sin
    # sesión. `_load_sale` exige un usuario y un verificador de sesión que
    # respondan por la sucursal; el barrido no tiene ninguno (lo llaman el ciclo
    # periódico y el CASH_SHIFT_CLOSED con `ExpireSuspendedSalesUseCase()`), y
    # tomar como actor a quien suspendió dejaría sin expirar —y con su reserva—
    # las ventas de un usuario dado de baja o cambiado de sucursal, contra la
    # decisión del 2026-11-02 (vigencia de 8 h / al cerrar caja). El alcance lo
    # pone el propio barrido: al cerrar caja sólo toca ventas de la sucursal del
    # turno, y la venta recargada se compara contra esa sucursal.
    "suspension_sweep_use_cases.py": (
        1, "barrido de fondo sin sesión; alcance = sucursal del barrido"),
}


def test_use_cases_load_sales_only_through_the_branch_scoped_loader():
    allowed = {"_base.py", "receipt_use_cases.py"}   # el cargador y el del ticket (con alcance)
    offenders = []
    for path, text in _sources():
        if path.parent.name != "use_cases" or path.name in allowed:
            continue
        calls = text.count("uow.sales.get(")
        tolerated = NAMED_EXCEPTIONS.get(path.name, (0, ""))[0]
        if calls > tolerated:
            offenders.append(f"{path.relative_to(ROOT)}: {calls} > {tolerated}")
    assert not offenders, offenders


def test_the_sweep_exception_keeps_its_branch_check():
    text = (SALES_APP / "use_cases" / "suspension_sweep_use_cases.py").read_text(encoding="utf-8")
    assert "sale.branch_id != expected_branch_id" in text
    assert "expected_branch_id=branch_id" in text


def test_the_receipt_loader_checks_the_branch():
    text = (SALES_APP / "use_cases" / "receipt_use_cases.py").read_text(encoding="utf-8")
    assert "require_branch(" in text
