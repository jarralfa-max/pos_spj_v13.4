"""SDLC-INV-003 — un solo resolvedor de ubicación (``StockLocationResolver``) para
todos los flujos que mueven stock sin ubicación explícita: nunca la sucursal ni
el id del almacén como si fueran una ubicación.

Por flujo: compra, ajuste, cuarentena (entrar/liberar/disponer), inspección de
recepción, venta sin existencia, devolución sin origen y merma. Transferencias y
producción ya lo usaban (`transfers_inventory_gateway.py`, Procesamiento).
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.application.event_handlers.inventory.purchase_stock_entry_bridge import (
    CanonicalPurchaseStockEntryHandler,
)
from backend.application.inventory.authorization import InventoryAuthorizationPolicy
from backend.application.inventory.queries.stock_location_resolver import (
    StockLocationResolver,
)
from backend.application.inventory.use_cases import (
    CreateAdjustmentUseCase,
    DisposeQuarantineUseCase,
    PostAdjustmentUseCase,
    PostInventoryMovementUseCase,
    QuarantineStockUseCase,
    ReleaseQuarantineUseCase,
)
from backend.domain.inventory.enums import AdjustmentReason, QuarantineReason
from backend.shared.ids import new_uuid
from tests.integration.meat_processing._generic_plant import Planta, build_db

_AUTH = InventoryAuthorizationPolicy.permissive_for_tests()


@pytest.fixture
def planta():
    conn = build_db()
    p = Planta(conn)
    yield p
    conn.close()


def _cubetas(p, producto):
    """{(almacén, ubicación, estado): cantidad} con saldo distinto de cero."""
    return {(w, l, s): Decimal(str(q)) for w, l, s, q in p.conn.execute(
        "SELECT warehouse_id, location_id, inventory_status, quantity FROM inventory_balances"
        " WHERE product_id=? AND CAST(quantity AS NUMERIC) <> 0", (producto,))}


def test_compra_sin_almacen_ni_ubicacion_entra_al_almacen_de_compra(planta):
    p = planta
    producto = p.producto("Arrachera")
    CanonicalPurchaseStockEntryHandler(p.conn, use_case=PostInventoryMovementUseCase(_AUTH)).handle({
        "event_id": new_uuid(), "operation_id": new_uuid(), "branch_id": p.branch,
        "user_id": p.gerente, "goods_receipt_id": new_uuid(),
        "lines": [{"product_id": producto, "quantity": "7"}]})

    assert _cubetas(p, producto) == {(p.warehouse, p.ubicacion, "AVAILABLE"): Decimal("7")}


def test_ajuste_sin_ubicacion_usa_la_ubicacion_con_existencia(planta):
    p = planta
    producto = p.producto("Costilla")
    p.existencia(producto, "10")
    r = CreateAdjustmentUseCase(_AUTH).execute(
        p.conn, folio="A-1", branch_id=p.branch, warehouse_id=p.warehouse,
        reason=AdjustmentReason.DAMAGE, lines=[{"product_id": producto,
                                               "quantity_delta": Decimal("-3")}],
        operation_id=new_uuid(), actor_user_id=p.gerente)
    assert r.success, r.message
    post = PostAdjustmentUseCase(_AUTH, cost_reader_factory=lambda _c: _SinCosto()).execute(
        p.conn, adjustment_id=r.entity_id, operation_id=new_uuid(), actor_user_id=p.gerente)

    assert post.success, post.message
    assert _cubetas(p, producto) == {(p.warehouse, p.ubicacion, "AVAILABLE"): Decimal("7")}


class _SinCosto:
    def unit_cost(self, *_a, **_k):
        return None


def test_cuarentena_sin_ubicacion_retiene_y_libera_en_la_misma_ubicacion(planta):
    p = planta
    producto = p.producto("Molida")
    p.existencia(producto, "10")
    q = QuarantineStockUseCase(_AUTH).execute(
        p.conn, product_id=producto, branch_id=p.branch, warehouse_id=p.warehouse,
        reason=QuarantineReason.QUALITY_FAILURE, quantity=Decimal("4"),
        operation_id=new_uuid(), actor_user_id=p.gerente)
    assert q.success, q.message
    assert _cubetas(p, producto) == {(p.warehouse, p.ubicacion, "AVAILABLE"): Decimal("6"),
                                     (p.warehouse, p.ubicacion, "QUARANTINED"): Decimal("4")}

    r = ReleaseQuarantineUseCase(_AUTH, self_release_forbidden=False).execute(
        p.conn, quarantine_id=q.entity_id, operation_id=new_uuid(), actor_user_id=p.inspector)
    assert r.success, r.message
    assert _cubetas(p, producto) == {(p.warehouse, p.ubicacion, "AVAILABLE"): Decimal("10")}


def test_disponer_cuarentena_sale_de_la_ubicacion_real(planta):
    p = planta
    producto = p.producto("Hígado")
    p.existencia(producto, "5")
    q = QuarantineStockUseCase(_AUTH).execute(
        p.conn, product_id=producto, branch_id=p.branch, warehouse_id=p.warehouse,
        reason=QuarantineReason.QUALITY_FAILURE, quantity=Decimal("2"),
        operation_id=new_uuid(), actor_user_id=p.gerente)
    d = DisposeQuarantineUseCase(_AUTH).execute(
        p.conn, quarantine_id=q.entity_id, operation_id=new_uuid(), actor_user_id=p.inspector)

    assert d.success, d.message
    assert _cubetas(p, producto) == {(p.warehouse, p.ubicacion, "AVAILABLE"): Decimal("3")}


def test_el_resolvedor_prefiere_la_ubicacion_del_lote(planta):
    p = planta
    producto = p.producto("Lomo")
    otra = new_uuid()
    p.conn.execute("INSERT INTO storage_locations (id, warehouse_id, code, name, location_type,"
                   " status) VALUES (?,?,?,?,'STORAGE','ACTIVE')",
                   (otra, p.warehouse, "RACK-1", "Rack 1"))
    p.existencia(producto, "50")  # sin lote, ubicación técnica
    lote = p.existencia(producto, "1", lote="L-RACK")
    p.conn.execute("UPDATE inventory_balances SET location_id=? WHERE lot_id=?", (otra, lote))

    resolver = StockLocationResolver(p.conn)
    assert resolver.resolve(product_id=producto, branch_id=p.branch,
                            warehouse_id=p.warehouse, lot_id=lote) == otra
    assert resolver.resolve(product_id=producto, branch_id=p.branch,
                            warehouse_id=p.warehouse) == p.ubicacion
    assert resolver.resolve(product_id=producto, branch_id=p.branch, warehouse_id=p.warehouse,
                            location_id="explicita") == "explicita"


def test_venta_sin_existencia_y_devolucion_sin_origen_no_usan_la_sucursal(planta):
    from backend.infrastructure.integrations.sales_inventory_client import SalesInventoryClient

    p = planta
    producto = p.producto("Chuleta")
    cliente = SalesInventoryClient(p.conn, branch_id=p.branch, actor_user_id=p.gerente)

    assert cliente._fallback_location(producto) == p.ubicacion


def test_merma_usa_el_mismo_resolvedor(planta):
    from backend.infrastructure.persistence.loss_inventory_repository import (
        LossInventoryRepository,
    )

    p = planta
    producto = p.producto("Falda")
    p.existencia(producto, "3")
    assert LossInventoryRepository(p.conn).resolve_location(
        product_id=producto, branch_id=p.branch, warehouse_id=p.warehouse) == p.ubicacion
