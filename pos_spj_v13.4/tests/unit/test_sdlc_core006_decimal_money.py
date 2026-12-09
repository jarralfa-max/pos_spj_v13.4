"""SDLC-CORE-006: Decimal de punta a punta en las rutas con float residual.

Cada caso usa importes que en binario no son exactos (0.1 + 0.2, 1.005): con
`float` o `CAST(... AS REAL)` el resultado se desvía; con Decimal no.
"""
from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

PKG = Path(__file__).resolve().parents[2]


# ── lealtad: vista previa del canje ─────────────────────────────────────────
def test_la_vista_previa_de_lealtad_devuelve_decimal():
    from backend.infrastructure.integrations.sales_loyalty_client import SalesLoyaltyClient

    settings = SimpleNamespace(point_value=Decimal("0.10"), min_points=10,
                               max_percent=Decimal("0.30"))
    stub = SimpleNamespace(_query=SimpleNamespace(settings=lambda: settings))
    preview = SimpleNamespace(available_points=50, max_redeemable_points=30,
                              max_discount=Decimal("3.30"), requested_points=3,
                              discount=Decimal("0.30"), subtotal=Decimal("10.10"),
                              total_after_discount=Decimal("9.80"))
    shape = SalesLoyaltyClient._as_legacy_shape(stub, preview, customer_id="c1")
    for clave, esperado in (("valor_por_punto", "0.10"), ("max_pct_canje", "0.30"),
                            ("descuento_maximo", "3.30"), ("descuento", "0.30"),
                            ("total_original", "10.10"),
                            ("total_con_descuento", "9.80")):
        assert shape[clave] == Decimal(esperado), clave
        assert isinstance(shape[clave], Decimal), clave


# ── recibo de venta ──────────────────────────────────────────────────────────
def test_el_recibo_lleva_importes_decimal():
    from backend.infrastructure.integrations.sales_receipt_client import SalesReceiptClient

    linea = SimpleNamespace(name="Pollo", unit="KG", quantity=Decimal("1.005"),
                            unit_price=Decimal("0.10"), line_total=Decimal("0.30"))
    recibo = SimpleNamespace(
        folio="F1", sale_id="s1", created_at="2026-12-07", cajero_nombre="Ana",
        cliente_nombre="Público", lines=(linea,), subtotal=Decimal("0.30"),
        discount_total=Decimal("0"), tax_total=Decimal("0"), total=Decimal("0.30"),
        forma_pago="CASH", efectivo_recibido=Decimal("1.00"), cambio=Decimal("0.70"),
        payment_references=())
    payload = SalesReceiptClient._to_ticket_payload(recibo)
    item = payload["items"][0]
    assert item["cantidad"] == Decimal("1.005") and isinstance(item["cantidad"], Decimal)
    assert item["precio_unitario"] == Decimal("0.10")
    assert payload["totales"]["total_final"] == Decimal("0.30")
    assert isinstance(payload["totales"]["total_final"], Decimal)
    assert payload["pago"]["cambio"] == Decimal("0.70")
    assert isinstance(payload["pago"]["efectivo_recibido"], Decimal)


# ── calidad: lo retenido en cuarentena ───────────────────────────────────────
def test_lo_retenido_en_cuarentena_se_suma_exacto():
    from backend.application.quality.queries import PendingInspectionsQueryService

    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE quality_inspections (id TEXT, product_id TEXT, lot_id TEXT,
            branch_id TEXT, status TEXT, requested_at TEXT, source_module TEXT);
        CREATE TABLE products (id TEXT, name TEXT);
        CREATE TABLE inventory_lots (id TEXT, lot_code TEXT);
        CREATE TABLE inventory_balances (product_id TEXT, lot_id TEXT,
            inventory_status TEXT, quantity TEXT);
        INSERT INTO quality_inspections VALUES ('i1','p1','l1','b1','PENDING','2026','X');
        INSERT INTO products VALUES ('p1','Pollo');
        INSERT INTO inventory_lots VALUES ('l1','L-1');
        INSERT INTO inventory_balances VALUES ('p1','l1','QUARANTINED','0.1');
        INSERT INTO inventory_balances VALUES ('p1','l1','QUARANTINED','0.2');
        INSERT INTO inventory_balances VALUES ('p1','l1','AVAILABLE','5');
    """)
    [pendiente] = PendingInspectionsQueryService(conn).list_pending("b1")
    assert pendiente.held_quantity == Decimal("0.3")


# ── analítica de inventario ──────────────────────────────────────────────────
def test_la_analitica_de_inventario_suma_exacto():
    from backend.application.inventory.analytics.inventory_analytics_service import (
        InventoryAnalyticsService,
    )

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE inventory_balances (product_id TEXT, branch_id TEXT,
            warehouse_id TEXT, inventory_status TEXT, quantity TEXT);
        INSERT INTO inventory_balances VALUES ('p1','b1','w1','AVAILABLE','0.1');
        INSERT INTO inventory_balances VALUES ('p2','b1','w1','AVAILABLE','0.2');
    """)
    grafica = InventoryAnalyticsService(conn).stock_by_warehouse_chart(branch_id="b1")
    assert list(grafica.series[0].data) == [0.3]


# ── proveedores: saldos ──────────────────────────────────────────────────────
def _payables(conn, *montos):
    conn.execute("CREATE TABLE payables (supplier_id TEXT, outstanding_amount TEXT,"
                 " status TEXT, due_date TEXT)")
    for monto in montos:
        conn.execute("INSERT INTO payables VALUES ('s1', ?, 'OPEN', '2000-01-01')", (monto,))


def test_el_saldo_de_proveedor_se_redondea_en_decimal():
    from backend.application.suppliers.queries.supplier_read_services import (
        SupplierFinancialSummaryQueryService,
    )

    conn = sqlite3.connect(":memory:")
    _payables(conn, "1.005")
    resumen = SupplierFinancialSummaryQueryService(conn).summary("s1")
    assert resumen["balance"] == "1.01"
    assert resumen["overdue"] == "1.01"


# ── depreciación: total en una sola moneda ───────────────────────────────────
def test_la_corrida_de_depreciacion_no_mezcla_monedas(monkeypatch):
    from backend.application.use_cases.finance import run_depreciation_use_case as mod
    from backend.domain.finance.exceptions import CurrencyMismatchError
    from backend.domain.finance.value_objects.money import Money

    guardadas = []
    uow = SimpleNamespace(
        fixed_assets=SimpleNamespace(
            save_run=lambda **kw: guardadas.append(kw) or "run-1"),
        audit=lambda *a, **kw: None)
    monkeypatch.setattr(mod, "publish_finance_event", lambda *a, **kw: None)

    mismas = [("a1", Money(Decimal("10.10"), "MXN"), "e1"),
              ("a2", Money(Decimal("0.20"), "MXN"), "e2")]
    assert mod.record_run_in(uow, "2026-11", mismas, operation_id="op",
                             created_by="u") == "run-1"
    assert guardadas[-1]["currency_code"] == "MXN"

    mezcladas = [("a1", Money(Decimal("10"), "MXN"), "e1"),
                 ("a2", Money(Decimal("5"), "USD"), "e2")]
    with pytest.raises(CurrencyMismatchError):
        mod.record_run_in(uow, "2026-11", mezcladas, operation_id="op2", created_by="u")


def _activo(code, name, currency):
    from backend.domain.finance.entities.fixed_asset import FixedAsset
    from backend.domain.finance.value_objects.money import Money

    return FixedAsset.create(name, Money(Decimal("100"), currency), Money.zero(currency),
                             12, "op", asset_code=code)


def test_monedas_distintas_listan_cada_activo_frente_a_la_esperada():
    """Decisión 2026-12-08: el error nombra cada activo fuera de la moneda base."""
    from backend.domain.finance.exceptions import (
        CurrencyMismatchError,
        DepreciationCurrencyMismatchError,
    )
    from backend.domain.finance.services.depreciation_service import DepreciationDomainService

    activos = [_activo("AF-1", "Vitrina", "MXN"), _activo("AF-2", "Camión", "USD"),
               _activo("", "Laptop", "EUR")]
    with pytest.raises(DepreciationCurrencyMismatchError) as caught:
        DepreciationDomainService.ensure_single_currency(activos, "2026-11", "mxn")
    error = caught.value
    assert isinstance(error, CurrencyMismatchError)
    assert error.expected_currency == "MXN"
    assert error.mismatched == [("AF-2 — Camión", "USD"), ("Laptop", "EUR")]
    assert str(error) == (
        "La depreciación de 2026-11 mezcla monedas: se esperaba MXN y estos activos están "
        "en otra moneda: AF-2 — Camión (USD); Laptop (EUR). Corrija la moneda de esos "
        "activos y vuelva a correr la depreciación.")


def test_una_sola_moneda_no_se_rechaza_aunque_no_sea_la_base():
    """Sin mezcla no hay total ambiguo: el comportamiento previo se conserva."""
    from backend.domain.finance.services.depreciation_service import DepreciationDomainService

    DepreciationDomainService.ensure_single_currency(
        [_activo("AF-1", "Vitrina", "USD"), _activo("AF-2", "Camión", "USD")], "2026-11", "MXN")
    DepreciationDomainService.ensure_single_currency([], "2026-11", "MXN")


# ── guardia: no vuelve el float en estas rutas ───────────────────────────────
_RUTAS = (
    "backend/infrastructure/integrations/sales_loyalty_client.py",
    "backend/infrastructure/integrations/sales_receipt_client.py",
    "backend/application/quality/queries.py",
    "backend/application/inventory/analytics/inventory_analytics_service.py",
    "backend/application/suppliers/queries/supplier_read_services.py",
    "backend/application/use_cases/finance/run_depreciation_use_case.py",
)


#: Usos de float que no son dinero ni cantidad (una calificación promedio).
_PERMITIDOS = ("round(float(avg), 1)",)


@pytest.mark.parametrize("ruta", _RUTAS)
def test_las_rutas_de_dinero_no_usan_float(ruta):
    texto = (PKG / ruta).read_text(encoding="utf-8")
    for permitido in _PERMITIDOS:
        texto = texto.replace(permitido, "")
    assert "float(" not in texto, f"{ruta} convierte a float"
    assert "AS REAL" not in texto.upper(), f"{ruta} suma con CAST(... AS REAL)"
