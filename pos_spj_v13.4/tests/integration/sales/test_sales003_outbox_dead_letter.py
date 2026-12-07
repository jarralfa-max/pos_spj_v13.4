"""SDLC-SALES-003 — el outbox de ventas cuenta intentos y manda a DEAD_LETTER.

Antes `sales_outbox` no tenía contador de intentos ni error registrado: un
`SALE_COMPLETED` que siempre fallaba se reintentaba en cada operación del POS y
sólo quedaba en el log; la venta nunca llegaba al mayor y nadie lo veía. Ahora,
como `cash_outbox`, registra intentos y último error, pasa a DEAD_LETTER tras
`MAX_ATTEMPTS` y una consulta de salud lo muestra.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from backend.application.sales.integrations.wiring import (
    MAX_ATTEMPTS,
    dispatch_sales_outbox,
    sales_outbox_health,
)
from backend.infrastructure.db.repositories.sales.outbox_repository import (
    SalesOutboxRepository,
)
from backend.infrastructure.db.schema.sales_schema import create_sales_schema
from backend.shared.ids import new_uuid


class _Bus:
    def __init__(self, *, poison=()):
        self.poison = set(poison)
        self.published = []

    def publish(self, name, envelope, strict=False):
        if envelope.get("event_id") in self.poison:
            raise ValueError("gross - discount != net")
        self.published.append(envelope["event_id"])
        return 1


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_sales_schema(c)
    yield c
    c.close()


def _encolar(conn, nombre="SALE_COMPLETED"):
    event_id = new_uuid()
    SalesOutboxRepository(conn).enqueue(
        event_id=event_id, event_name=nombre,
        payload_json=json.dumps({"event_id": event_id, "payload": {}}),
        operation_id=new_uuid())
    conn.commit()
    return event_id


def _fila(conn, event_id):
    return conn.execute("SELECT status, attempt_count, last_error FROM sales_outbox "
                        "WHERE event_id=?", (event_id,)).fetchone()


def test_un_fallo_cuenta_el_intento_y_guarda_el_error(conn):
    malo = _encolar(conn)
    r = dispatch_sales_outbox(conn, _Bus(poison={malo}))
    assert r["failed"] == 1
    fila = _fila(conn, malo)
    assert fila["status"] == "PENDING" and fila["attempt_count"] == 1
    assert "gross - discount != net" in fila["last_error"]


def test_tras_max_intentos_pasa_a_dead_letter_y_deja_de_reintentarse(conn):
    malo, bueno = _encolar(conn), _encolar(conn)
    bus = _Bus(poison={malo})
    for _ in range(MAX_ATTEMPTS):
        dispatch_sales_outbox(conn, bus)
    fila = _fila(conn, malo)
    assert fila["status"] == "DEAD_LETTER" and fila["attempt_count"] == MAX_ATTEMPTS
    assert _fila(conn, bueno)["status"] == "DISPATCHED"
    r = dispatch_sales_outbox(conn, bus)
    assert r["pending"] == 0 and r["failed"] == 0


def test_la_consulta_de_salud_muestra_los_dead_letter(conn):
    malo = _encolar(conn)
    _encolar(conn)
    bus = _Bus(poison={malo})
    for _ in range(MAX_ATTEMPTS):
        dispatch_sales_outbox(conn, bus)
    _encolar(conn)          # uno nuevo, todavía pendiente
    salud = sales_outbox_health(conn)
    assert salud["pending"] == 1 and salud["dead_letter"] == 1
    muerto = salud["dead_letters"][0]
    assert muerto["event_id"] == malo and muerto["event_name"] == "SALE_COMPLETED"
    assert muerto["attempt_count"] == MAX_ATTEMPTS and muerto["last_error"]
