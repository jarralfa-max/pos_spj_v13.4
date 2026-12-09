"""SDLC-ARQ-IDEM-005 — vocabulario común de estados de operación.

Antes cada entidad tenía su propio conjunto (ventas DRAFT…REVERSED sin CHECK,
`payment_records` DRAFT/CONFIRMED/REVERSED/CANCELLED, replicación
PENDING/RETRY/CONFLICT/DEAD) y no había forma uniforme de saber si una
operación quedó rechazada o compensada.
"""

from __future__ import annotations

import sqlite3

import pytest

from backend.domain.sales.enums import SaleStatus
from backend.domain.sales.events import SaleEvents, sale_event_payload
from backend.infrastructure.db.schema.sales_schema import create_sales_schema
from backend.shared.ids import new_uuid
from backend.shared.operation_state import (
    STATE_MAPS,
    OperationState,
    UnknownLocalStateError,
    operation_state,
)


def test_cada_estado_de_venta_tiene_traduccion():
    for status in SaleStatus:
        assert isinstance(operation_state("sales.sale", status.value), OperationState)
    assert set(STATE_MAPS["sales.sale"]) == {s.value for s in SaleStatus}


@pytest.mark.parametrize("contrato, local, comun", [
    ("sales.sale", "COMPLETED", "CONFIRMED"),
    ("sales.sale", "CANCELLED", "REJECTED"),
    ("sales.sale", "REVERSED", "COMPENSATED"),
    ("sales.sale", "RETURNED_FULLY", "COMPENSATED"),
    ("sales.sale", "SUSPENDED", "PENDING"),
    ("cash.payment_record", "REVERSED", "COMPENSATED"),
    ("cash.payment_record", "CANCELLED", "REJECTED"),
    ("outbox.event", "DEAD_LETTER", "REJECTED"),
    ("sync.replication", "CONFLICT", "REJECTED"),
    ("sync.replication", "SYNCED", "CONFIRMED"),
    ("sync.replication", "RETRY", "PENDING"),
])
def test_mapa_documentado(contrato, local, comun):
    assert operation_state(contrato, local).value == comun


def test_estado_desconocido_no_se_adivina():
    with pytest.raises(UnknownLocalStateError):
        operation_state("sales.sale", "COMPLETADA")
    with pytest.raises(UnknownLocalStateError):
        operation_state("no.existe", "DRAFT")


def test_el_mapa_de_replicacion_cubre_el_check_de_la_350():
    # migrations/standalone/350_replication_engine.py: state IN (...)
    assert set(STATE_MAPS["sync.replication"]) == {
        "PENDING", "IN_FLIGHT", "RETRY", "SYNCED", "CONFLICT", "DEAD"}


def test_el_mapa_de_pagos_cubre_el_check_de_la_175():
    assert set(STATE_MAPS["cash.payment_record"]) == {
        "DRAFT", "CONFIRMED", "REVERSED", "CANCELLED"}


@pytest.mark.parametrize("evento, comun", [
    (SaleEvents.COMPLETED, "CONFIRMED"), (SaleEvents.CANCELLED, "REJECTED"),
    (SaleEvents.RETURNED, "COMPENSATED"), (SaleEvents.REVERSED, "COMPENSATED"),
])
def test_el_evento_terminal_lleva_el_estado_comun_en_su_payload(evento, comun):
    sobre = sale_event_payload(evento, operation_id=new_uuid(), entity_id=new_uuid(),
                               branch_id=new_uuid(), user_id=new_uuid(), total="10")
    assert sobre["payload"]["operation_state"] == comun


def test_un_evento_no_terminal_no_inventa_estado():
    sobre = sale_event_payload(SaleEvents.LINE_ADDED, operation_id=new_uuid(),
                               entity_id=new_uuid(), branch_id=new_uuid(),
                               user_id=new_uuid())
    assert "operation_state" not in sobre["payload"]


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    create_sales_schema(c)
    yield c
    c.close()


def _insertar(conn, status):
    conn.execute("INSERT INTO sales (id, branch_id, cashier_user_id, operation_id, status,"
                 " created_at) VALUES (?,?,?,?,?, 'x')",
                 (new_uuid(), new_uuid(), new_uuid(), new_uuid(), status))


def test_check_de_estado_en_ventas_rechaza_un_estado_inexistente(conn):
    with pytest.raises(sqlite3.IntegrityError):
        _insertar(conn, "COMPLETADA")
    _insertar(conn, "DRAFT")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE sales SET status='PAGADA'")
    conn.execute("UPDATE sales SET status='ACTIVE'")
    assert conn.execute("SELECT status FROM sales").fetchone()[0] == "ACTIVE"
