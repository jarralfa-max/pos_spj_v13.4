"""SDLC-SALES-004 — decisión del responsable del 2026-12-08 (1): la auditoría
de la liberación de la reserva de una venta suspendida que expira registra
AMBOS: qué proceso (y, si lo hubo, quién) la liberó, y quién suspendió la venta.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backend.application.inventory.use_cases.reservation_use_cases import (
    ReleaseReservationUseCase,
)
from backend.application.sales.use_cases.suspension_sweep_use_cases import (
    EXPIRY_SOURCE_MODULE,
    PERIODIC_TRIGGER,
    SHIFT_CLOSED_TRIGGER,
    ExpireSuspendedSalesUseCase,
)
from backend.shared.ids import new_uuid
from tests.unit._canonical_stock import allow_all_inventory
from tests.unit.test_sales_suspension import (  # noqa: F401 - fixture
    _backdate_suspension,
    _suspend_a_sale,
    conn,
)


def _release_rows(conn, sale_id: str) -> list:
    return conn.execute(
        "SELECT a.user_id, a.source_module, a.reason, a.after_json"
        " FROM inventory_audit_log a JOIN inventory_reservation r ON r.id = a.entity_id"
        " WHERE a.entity_type='RESERVATION' AND a.action='RELEASED'"
        " AND r.source_document_id=?", (sale_id,)).fetchall()


def _released_events(conn, sale_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT payload_json FROM inventory_outbox"
        " WHERE event_name='INVENTORY_RESERVATION_RELEASED'").fetchall()
    eventos = [json.loads(row["payload_json"]) for row in rows]
    return [e for e in eventos if e.get("source_document_id") == sale_id]


def _cancelled_inner(conn, sale_id: str) -> dict:
    row = conn.execute(
        "SELECT payload_json FROM sales_outbox WHERE event_name='SALE_CANCELLED'"
        " AND payload_json LIKE ?", (f'%"entity_id": "{sale_id}"%',)).fetchone()
    assert row is not None
    return json.loads(row["payload_json"])["payload"]


def test_el_barrido_periodico_audita_el_proceso_y_a_quien_suspendio(conn):
    sale_id, cashier, _branch = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_id, hours_ago=9)

    # Sin política inyectada: la concesión real de Inventario.
    result = ExpireSuspendedSalesUseCase().sweep(conn)
    assert result.expired_sale_ids == (sale_id,)

    rows = _release_rows(conn, sale_id)
    assert rows, "la liberación no dejó fila RELEASED en inventory_audit_log"
    for row in rows:
        assert row["user_id"] == cashier                 # en nombre de quien suspendió
        assert row["source_module"] == EXPIRY_SOURCE_MODULE
        detalle = json.loads(row["after_json"])
        assert detalle["suspended_by_user_id"] == cashier
        assert detalle["sale_id"] == sale_id
        assert detalle["released_by"]["process"] == EXPIRY_SOURCE_MODULE
        assert detalle["released_by"]["trigger"] == PERIODIC_TRIGGER
        assert detalle["released_by"]["user_id"] is None   # nadie lo disparó a mano
        assert detalle["released_by"]["max_age_hours"] == 8

    eventos = _released_events(conn, sale_id)
    assert eventos and all(
        e["release_audit"]["suspended_by_user_id"] == cashier
        and e["release_audit"]["released_by"]["trigger"] == PERIODIC_TRIGGER
        for e in eventos)

    inner = _cancelled_inner(conn, sale_id)
    assert inner["suspended_by_user_id"] == cashier
    assert inner["released_by"]["trigger"] == PERIODIC_TRIGGER


def test_el_cierre_de_caja_audita_quien_cerro_el_turno_y_quien_suspendio(conn):
    from backend.application.sales.integrations.wiring import on_cash_shift_closed

    sale_id, cashier, branch = _suspend_a_sale(conn)
    supervisor = new_uuid()        # el Corte Z lo opera alguien distinto del cajero
    shift_id = new_uuid()
    closed_at = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(
        timespec="seconds")

    expired = on_cash_shift_closed(conn, {
        "event_id": new_uuid(), "operation_id": new_uuid(), "entity_id": shift_id,
        "branch_id": branch, "user_id": supervisor,
        "payload": {"branch_id": branch, "cashier_user_id": cashier,
                    "shift_id": shift_id, "closed_at": closed_at}})
    assert expired == 1

    rows = _release_rows(conn, sale_id)
    assert rows
    for row in rows:
        assert row["user_id"] == cashier
        detalle = json.loads(row["after_json"])
        assert detalle["suspended_by_user_id"] == cashier
        assert detalle["released_by"] == {
            "process": EXPIRY_SOURCE_MODULE, "trigger": SHIFT_CLOSED_TRIGGER,
            "user_id": supervisor, "shift_id": shift_id}

    inner = _cancelled_inner(conn, sale_id)
    assert inner["released_by"]["user_id"] == supervisor
    assert inner["suspended_by_user_id"] == cashier


def test_una_liberacion_sin_proceso_conserva_su_auditoria_de_siempre(conn):
    """Sin `release_audit` (cancelación manual, pedidos, …) la fila RELEASED
    queda como antes: módulo `inventory` y sin `after_json`."""
    sale_id, cashier, _branch = _suspend_a_sale(conn)
    reservation = conn.execute(
        "SELECT id FROM inventory_reservation WHERE source_document_id=?",
        (sale_id,)).fetchone()

    result = ReleaseReservationUseCase(allow_all_inventory()).execute(
        conn, reservation_id=reservation["id"], operation_id=new_uuid(),
        actor_user_id=cashier, reason="cancelada")
    assert result.success, result.message

    (row,) = _release_rows(conn, sale_id)
    assert row["source_module"] == "inventory"
    assert row["after_json"] is None
    (evento,) = _released_events(conn, sale_id)
    assert "release_audit" not in evento
