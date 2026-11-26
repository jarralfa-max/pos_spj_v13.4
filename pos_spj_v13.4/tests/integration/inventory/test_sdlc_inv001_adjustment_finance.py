"""SDLC-INV-001 — un ajuste de inventario posteado (incluido el que nace de un
conteo) llega al mayor: un asiento balanceado por ajuste, valuado al costo vigente
del producto, idempotente al reintentar el despacho, y su reverso revierte el
asiento.

Antes: ``PostAdjustmentUseCase`` sólo dejaba ``INVENTORY_ADJUSTMENT_POSTED`` en el
``inventory_outbox`` (que sólo lee la replicación central) y
``InventoryAdjustmentHandler`` no tenía suscriptor: el mayor nunca se enteraba.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal

import pytest

from backend.application.finance.wiring import finance_periodic_tick, wire_finance
from backend.application.inventory.use_cases import (
    CreateAdjustmentUseCase,
    PostAdjustmentUseCase,
    PostInventoryMovementUseCase,
    ReverseAdjustmentUseCase,
)
from backend.application.services.finance.finance_bootstrap import bootstrap_finance
from backend.domain.finance.enums import JournalEntryStatus, PostingPurpose
from backend.domain.inventory.entities.inventory_movement import (
    InventoryMovement,
    InventoryMovementLine,
)
from backend.domain.inventory.enums import AdjustmentReason, MovementType
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.infrastructure.db.schema.finance_schema import create_finance_schema
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
from backend.shared.events.application_bus import ApplicationEventBus

TODAY = date.today()


class _Costos:
    """Lector de costo inyectado (mismo contrato que ``PricingReadFacade``)."""

    costos = {"p1": Decimal("50")}

    def __init__(self, _conn) -> None:
        pass

    def unit_cost(self, product_id, branch_id=None):
        return self.costos.get(product_id)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_finance_schema(c)
    bootstrap_finance(c, today=TODAY)
    create_inventory_schema(c)
    c.execute(  # el ciclo de Finanzas también drena el outbox de Mermas
        "CREATE TABLE loss_outbox (id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE,"
        " event_name TEXT NOT NULL, aggregate_id TEXT NOT NULL, operation_id TEXT NOT NULL,"
        " causation_id TEXT, correlation_id TEXT NOT NULL, payload_json TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'PENDING', attempt_count INTEGER NOT NULL DEFAULT 0,"
        " created_at TEXT NOT NULL, next_attempt_at TEXT, dispatched_at TEXT, last_error TEXT)")
    c.commit()
    yield c
    c.close()


def _seed(conn, qty="10"):
    line = InventoryMovementLine.create(product_id="p1", quantity=Decimal(qty),
                                        to_location_id="loc1")
    mv = InventoryMovement.create(
        movement_type=MovementType.PURCHASE_RECEIPT, branch_id="b1", warehouse_id="w1",
        source_module="procurement", source_document_type="GR", source_document_id="gr1",
        operation_id="seed", created_by_user_id="u1", lines=[line])
    PostInventoryMovementUseCase().execute(conn, mv, actor_user_id="u1")


def _ajuste(conn, delta, op):
    r = CreateAdjustmentUseCase().execute(
        conn, folio=f"ADJ-{op}", branch_id="b1", warehouse_id="w1",
        reason=AdjustmentReason.DAMAGE,
        lines=[{"product_id": "p1", "quantity_delta": Decimal(str(delta)),
                "location_id": "loc1"}], operation_id=op, actor_user_id="clerk")
    assert r.success, r.message
    p = PostAdjustmentUseCase(cost_reader_factory=_Costos).execute(
        conn, adjustment_id=r.entity_id, operation_id=f"post-{op}", actor_user_id="clerk")
    assert p.success, p.message
    return r.entity_id


def _tick(conn):
    bus = ApplicationEventBus()
    wire_finance(bus, conn)
    return finance_periodic_tick(conn, bus, today=TODAY)


def _asiento(conn, adjustment_id):
    with FinanceUnitOfWork(conn) as uow:
        return uow.journal_entries.find_by_posting_reference(
            "inventory", adjustment_id, PostingPurpose.INVENTORY_ADJUSTMENT)


def _lineas(conn, entry):
    """{código de cuenta: (debe, haber)}"""
    filas = conn.execute(
        "SELECT a.code, l.debit_amount, l.credit_amount FROM journal_lines l"
        " JOIN accounts a ON a.id = l.account_id WHERE l.journal_entry_id=?",
        (entry.id,)).fetchall()
    return {str(c): (Decimal(str(d)), Decimal(str(h))) for c, d, h in filas}


def test_faltante_asienta_gasto_de_ajuste_contra_inventario(conn):
    _seed(conn)
    adj = _ajuste(conn, "-3", "a1")
    _tick(conn)
    entry = _asiento(conn, adj)
    assert entry is not None, "el ajuste posteado no llegó al mayor"
    assert entry.is_balanced()
    lineas = _lineas(conn, entry)
    assert lineas["5120"] == (Decimal("150"), Decimal("0"))
    assert lineas["1150"] == (Decimal("0"), Decimal("150"))


def test_sobrante_asienta_inventario_contra_ajuste(conn):
    _seed(conn)
    adj = _ajuste(conn, "2", "a2")
    _tick(conn)
    lineas = _lineas(conn, _asiento(conn, adj))
    assert lineas["1150"] == (Decimal("100"), Decimal("0"))
    assert lineas["5120"] == (Decimal("0"), Decimal("100"))


def test_reintentar_el_despacho_no_duplica_el_asiento(conn):
    _seed(conn)
    adj = _ajuste(conn, "-1", "a3")
    _tick(conn)
    conn.execute("UPDATE inventory_outbox SET status='PENDING'")  # reentrega forzada
    _tick(conn)
    _tick(conn)
    n = conn.execute(
        "SELECT COUNT(*) FROM journal_entries WHERE source_document_id=?", (adj,)).fetchone()[0]
    assert n == 1


def test_reversar_el_ajuste_revierte_su_asiento(conn):
    _seed(conn)
    adj = _ajuste(conn, "-2", "a4")
    _tick(conn)
    r = ReverseAdjustmentUseCase().execute(conn, adjustment_id=adj, operation_id="rev-a4",
                                           actor_user_id="boss", reason="error de captura")
    assert r.success, r.message
    _tick(conn)
    assert _asiento(conn, adj).status is JournalEntryStatus.REVERSED


def test_producto_sin_costo_queda_pendiente_y_visible(conn):
    _seed(conn)
    _Costos.costos = {}
    try:
        adj = _ajuste(conn, "-1", "a5")
        _tick(conn)
    finally:
        _Costos.costos = {"p1": Decimal("50")}
    assert _asiento(conn, adj) is None
    pendientes = conn.execute(
        "SELECT COUNT(*) FROM inventory_outbox WHERE event_name=? AND status='PENDING'",
        ("INVENTORY_ADJUSTMENT_REGISTERED",)).fetchone()[0]
    assert pendientes == 1


def test_sin_costo_al_postear_se_valua_cuando_hay_costo(conn):
    """El ajuste posteado sin costo vigente queda pendiente; en cuanto Costos lo
    tiene, el siguiente ciclo lo valúa y lo asienta una sola vez."""
    from backend.application.inventory.outbox_dispatcher import dispatch_inventory_outbox

    _seed(conn)
    _Costos.costos = {}
    try:
        adj = _ajuste(conn, "-2", "a6")
        bus = ApplicationEventBus()
        wire_finance(bus, conn)
        dispatch_inventory_outbox(conn, bus, cost_reader_factory=_Costos)
        assert _asiento(conn, adj) is None
        _Costos.costos = {"p1": Decimal("40")}
        dispatch_inventory_outbox(conn, bus, cost_reader_factory=_Costos)
        dispatch_inventory_outbox(conn, bus, cost_reader_factory=_Costos)
    finally:
        _Costos.costos = {"p1": Decimal("50")}
    lineas = _lineas(conn, _asiento(conn, adj))
    assert lineas["5120"] == (Decimal("80"), Decimal("0"))
