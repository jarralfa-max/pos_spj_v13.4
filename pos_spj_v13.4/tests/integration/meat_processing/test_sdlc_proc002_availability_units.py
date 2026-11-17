"""SDLC-PROC-002 — la disponibilidad para despiece respeta la unidad base del
producto (perfil del producto: ``products.base_unit_id`` → ``units_of_measure``),
con Decimal y sin ``CAST AS REAL``; un producto por pieza sin peso neto se
bloquea y pide pesaje; un error de consulta no se presenta como «sin lotes».
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.application.meat_processing.queries.direct_transformation_query_service import (
    DirectTransformationQueryError,
    DirectTransformationQueryService,
)
from tests.integration._reversible_cutting import active_yield_profile
from tests.integration.meat_processing._generic_plant import KG, Planta, build_db


@pytest.fixture
def conn():
    c = build_db()
    yield c
    c.close()


def _con_perfil(p: Planta, nombre: str, unidad: str, cantidad: str) -> tuple[str, str]:
    producto = p.producto(nombre)
    p.conn.execute("UPDATE products SET base_unit_id=? WHERE id=?", (unidad, producto))
    active_yield_profile(p.conn, product_id=producto, outputs=[
        {"product_id": p.producto(f"Corte de {nombre}"), "output_type": "MAIN_PRODUCT",
         "expected_yield_pct": "100", "unit_id": KG}])
    return producto, p.existencia(producto, cantidad, lote=f"L-{nombre}")


def test_piezas_sin_peso_neto_no_se_presentan_como_kg_y_piden_pesaje(conn):
    p = Planta(conn)
    _producto, lote = _con_perfil(p, "Pollo pieza", "unit-pza", "30")

    (fila,) = DirectTransformationQueryService(conn).lots(p.branch)

    assert fila.lot_id == lote
    assert fila.available_kg == Decimal("0")
    assert fila.available_pieces == Decimal("30")
    assert not fila.eligible and "pes" in fila.blocked_reason.lower()


def test_piezas_con_peso_neto_usan_el_peso_observado(conn):
    p = Planta(conn)
    producto, _lote = _con_perfil(p, "Canal pieza", "unit-pza", "2")
    conn.execute("UPDATE inventory_balances SET weight='181.350', reserved_weight='0.350'"
                 " WHERE product_id=?", (producto,))

    (fila,) = DirectTransformationQueryService(conn).lots(p.branch)

    assert fila.available_kg == Decimal("181.000")
    assert fila.available_pieces == Decimal("2") and fila.eligible


def test_kg_se_suman_con_decimal_exacto(conn):
    p = Planta(conn)
    producto, _lote = _con_perfil(p, "Res kg", KG, "12345678901234.567")

    (fila,) = DirectTransformationQueryService(conn).lots(p.branch)

    assert fila.available_kg == Decimal("12345678901234.567")


def test_un_error_de_consulta_no_es_sin_lotes(conn):
    p = Planta(conn)
    _con_perfil(p, "Res kg", KG, "10")
    conn.execute("DROP TABLE inventory_lots")
    servicio = DirectTransformationQueryService(conn)

    with pytest.raises(DirectTransformationQueryError):
        servicio.lots(p.branch)
    assert "no se pudo consultar" in (servicio.unavailable_reason(p.branch) or "").lower()
