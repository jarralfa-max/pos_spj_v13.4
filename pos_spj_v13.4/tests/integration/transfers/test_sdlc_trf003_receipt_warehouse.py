"""SDLC-TRF-003 — el almacén destino de la recepción se elige (o confirma) al
recibir; por omisión, en una sucursal con almacén de producción, la mercancía
entra DIRECTO a producción (decisión 2026-11-02) y el despiece la ve.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.application.inventory.use_cases.ensure_technical_locations import (
    EnsureTechnicalLocationsUseCase,
)
from backend.application.meat_processing.queries.direct_transformation_query_service import (
    DirectTransformationQueryService,
)
from backend.infrastructure.db.schema.transfers_schema import create_transfers_schema
from backend.shared.ids import new_uuid
from tests.integration._reversible_cutting import active_yield_profile
from tests.integration.meat_processing._generic_plant import KG, Planta, build_db
from tests.integration.transfers.test_sdlc_trf001_receipt_capture import _en_transito


@pytest.fixture
def mundo():
    conn = build_db()
    create_transfers_schema(conn)
    origen, destino = Planta(conn), Planta(conn)
    canal = origen.producto("Canal")
    origen.existencia(canal, "300", lote="L-PLANTA")
    produccion = new_uuid()
    conn.execute(
        "INSERT INTO warehouses (id, code, name, branch_id, warehouse_type, status,"
        " allow_sales_allocation, allow_purchase_receipt, allow_production, allow_quarantine,"
        " created_at, updated_at) VALUES (?,?,?,?,'STORE','ACTIVE',0,1,1,0,'x','x')",
        (produccion, f"PROD-{produccion[-6:]}", "Producción", destino.branch))
    EnsureTechnicalLocationsUseCase().execute(conn, warehouse_id=produccion)
    conn.execute("UPDATE warehouses SET allow_production=0 WHERE id=?", (destino.warehouse,))
    active_yield_profile(conn, product_id=canal, outputs=[
        {"product_id": new_uuid(), "output_type": "MAIN_PRODUCT", "expected_yield_pct": "100",
         "unit_id": KG}])
    conn.commit()
    yield conn, origen, destino, canal, produccion
    conn.close()


def _almacenes(conn, producto, sucursal):
    return {f[0]: Decimal(str(f[1])) for f in conn.execute(
        "SELECT warehouse_id, quantity FROM inventory_balances WHERE product_id=?"
        " AND branch_id=? AND CAST(quantity AS NUMERIC) <> 0", (producto, sucursal))}


def test_por_omision_entra_a_produccion_y_el_despiece_la_ve(mundo):
    conn, origen, destino, canal, produccion = mundo
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "100")
    detalle = ciclo.detail(tid)
    assert detalle["default_destination_warehouse_id"] == produccion
    assert produccion in {w for w, _n in detalle["destination_warehouses"]}

    assert ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": envio["pending_lines"][0]["line_id"], "quantity": "100",
         "accepted": True}])[0]

    assert _almacenes(conn, canal, destino.branch) == {produccion: Decimal("100")}
    (lote,) = DirectTransformationQueryService(conn).lots(destino.branch)
    assert lote.available_kg == Decimal("100.000")


def test_se_puede_elegir_otro_almacen_de_la_sucursal(mundo):
    conn, origen, destino, canal, _produccion = mundo
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "10")

    ok, mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": envio["pending_lines"][0]["line_id"], "quantity": "10", "accepted": True}],
        warehouse_id=destino.warehouse)

    assert ok, mensaje
    assert _almacenes(conn, canal, destino.branch) == {destino.warehouse: Decimal("10")}


def test_no_se_acepta_un_almacen_de_otra_sucursal(mundo):
    conn, origen, destino, canal, _produccion = mundo
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "10")

    ok, _mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": envio["pending_lines"][0]["line_id"], "quantity": "10", "accepted": True}],
        warehouse_id=origen.warehouse)

    assert ok is False
    assert _almacenes(conn, canal, destino.branch) == {}
