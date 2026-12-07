"""SDLC-PRICE-002 (parcial) — con dos listas de cliente activas, la elegida no
depende del orden físico de las filas.

Antes: `customer_list_id` hacía `... AND pl.status='ACTIVE' LIMIT 1` sin
`ORDER BY`, así que el precio cobrado dependía de cómo SQLite recorriera la
tabla. Ahora rige la asignación más reciente (desempate estable por id de lista).
"""

import sqlite3

import pytest

from backend.domain.pricing.entities.price_list import PriceList
from backend.domain.pricing.enums import PriceListKind
from backend.infrastructure.db.repositories.pricing.pricing_repository import (
    PricingRepository,
)
from backend.infrastructure.db.schema.pricing_schema import create_pricing_schema


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_pricing_schema(c)
    yield c
    c.close()


def _lista_cliente(repo, code):
    pl = PriceList(code=code, name=code, kind=PriceListKind.CUSTOMER)
    pl.submit(); pl.approve(approved_by_user_id="mgr"); pl.activate()
    repo.save_list(pl)
    return pl


def _asignar(conn, cliente, lista, cuando):
    conn.execute("INSERT INTO customer_price_list (customer_id, price_list_id, assigned_at) "
                 "VALUES (?,?,?)", (cliente, lista.id, cuando))


@pytest.mark.parametrize("orden_fisico", ["vieja_primero", "nueva_primero"])
def test_rige_la_asignacion_mas_reciente_sin_importar_el_orden_fisico(conn, orden_fisico):
    repo = PricingRepository(conn)
    vieja, nueva = _lista_cliente(repo, "MAY-1"), _lista_cliente(repo, "MAY-2")
    filas = [(vieja, "2026-01-01 10:00:00"), (nueva, "2026-06-01 10:00:00")]
    if orden_fisico == "nueva_primero":
        filas.reverse()
    for lista, cuando in filas:
        _asignar(conn, "cli1", lista, cuando)
    assert repo.customer_list_id("cli1") == nueva.id


def test_una_lista_inactiva_no_rige_aunque_sea_la_mas_reciente(conn):
    repo = PricingRepository(conn)
    activa, retirada = _lista_cliente(repo, "MAY-1"), _lista_cliente(repo, "MAY-2")
    retirada.deactivate()
    repo.save_list(retirada)
    _asignar(conn, "cli1", activa, "2026-01-01 10:00:00")
    _asignar(conn, "cli1", retirada, "2026-06-01 10:00:00")
    assert repo.customer_list_id("cli1") == activa.id
