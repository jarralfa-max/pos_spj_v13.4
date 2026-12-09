"""SDLC-SALES-004 — decisión del responsable del 2026-12-09: la expiración de una
venta suspendida aparece en Auditoría (`audit_logs`), porque libera reservas de
inventario. Actor: el SISTEMA (no una persona); además quién suspendió la venta
y, en el cierre de caja, quién operó el Corte Z. La cancelación manual no cambia.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.application.sales.audit import AUDIT_ENTITY, AUDIT_MODULE
from backend.application.sales.use_cases._base import SYSTEM_ACTOR
from backend.application.sales.use_cases.lifecycle_use_cases import CancelSaleUseCase
from backend.application.sales.use_cases.suspension_sweep_use_cases import (
    AUDIT_SUSPENDED_EXPIRED,
    EXPIRY_SOURCE_MODULE,
    PERIODIC_TRIGGER,
    SHIFT_CLOSED_TRIGGER,
    ExpireSuspendedSalesUseCase,
)
from backend.domain.sales.enums import SaleStatus
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from backend.shared.ids import new_uuid
from tests.unit._canonical_stock import allow_all_inventory
from tests.unit.test_sales_suspension import (  # noqa: F401 - fixture
    _allow_all,
    _backdate_suspension,
    _suspend_a_sale,
    conn,
)


def _reservation(conn, sale_id: str):
    return conn.execute(
        "SELECT id, status FROM inventory_reservation WHERE source_document_id=?",
        (sale_id,)).fetchone()


def _audit_rows(conn) -> list:
    return conn.execute("SELECT * FROM audit_logs").fetchall()


def _expiry_row(conn, sale_id: str):
    (row,) = conn.execute(
        "SELECT * FROM audit_logs WHERE accion=? AND entidad_id=?",
        (AUDIT_SUSPENDED_EXPIRED, sale_id)).fetchall()
    return row


def test_el_barrido_periodico_deja_fila_en_auditoria_con_actor_sistema(conn):
    sale_id, cashier, branch = _suspend_a_sale(conn)
    # Lo que la venta retiene: el asa de sus reservas en Inventario (sus filas
    # llevan `source_document_id` = esa asa).
    reservation_id = SaleRepository(conn).get(sale_id).inventory_reservation_id
    assert reservation_id and _reservation(conn, reservation_id) is not None
    _backdate_suspension(conn, sale_id, hours_ago=9)

    result = ExpireSuspendedSalesUseCase().sweep(conn)
    assert result.expired_sale_ids == (sale_id,)

    row = _expiry_row(conn, sale_id)
    assert row["usuario"] == SYSTEM_ACTOR            # el proceso, no una persona
    assert row["usuario"] != cashier
    assert row["modulo"] == AUDIT_MODULE
    assert row["entidad"] == AUDIT_ENTITY
    assert row["sucursal_id"] == branch
    antes = json.loads(row["valor_antes"])
    despues = json.loads(row["valor_despues"])
    assert antes["status"] == SaleStatus.SUSPENDED.value
    assert antes["inventory_reservation_id"] == reservation_id
    assert antes["suspended_by_user_id"] == cashier
    assert despues["status"] == SaleStatus.CANCELLED.value
    assert despues["inventory_reservation_id"] is None
    assert despues["released_reservation_id"] == reservation_id
    assert despues["trigger"] == PERIODIC_TRIGGER
    assert despues["suspended_by_user_id"] == cashier
    assert despues["released_by"]["process"] == EXPIRY_SOURCE_MODULE
    assert despues["released_by"]["user_id"] is None   # nadie lo disparó a mano
    assert despues["released_by"]["max_age_hours"] == 8
    detalles = json.loads(row["detalles"])
    assert detalles["reason"]
    # Mismo operation_id que el SALE_CANCELLED: se enlazan.
    evento = conn.execute(
        "SELECT operation_id FROM sales_outbox WHERE event_name='SALE_CANCELLED'"
        " AND payload_json LIKE ?", (f'%"entity_id": "{sale_id}"%',)).fetchone()
    assert detalles["operation_id"] == evento["operation_id"]


def test_el_cierre_de_caja_deja_fila_con_quien_opero_el_corte_z(conn):
    from backend.application.sales.integrations.wiring import on_cash_shift_closed

    sale_id, cashier, branch = _suspend_a_sale(conn)
    # Lo que la venta retiene: el asa de sus reservas en Inventario (sus filas
    # llevan `source_document_id` = esa asa).
    reservation_id = SaleRepository(conn).get(sale_id).inventory_reservation_id
    assert reservation_id and _reservation(conn, reservation_id) is not None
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

    row = _expiry_row(conn, sale_id)
    assert row["usuario"] == SYSTEM_ACTOR
    despues = json.loads(row["valor_despues"])
    assert despues["trigger"] == SHIFT_CLOSED_TRIGGER
    assert despues["released_reservation_id"] == reservation_id
    assert despues["suspended_by_user_id"] == cashier
    assert despues["released_by"] == {
        "process": EXPIRY_SOURCE_MODULE, "trigger": SHIFT_CLOSED_TRIGGER,
        "user_id": supervisor, "shift_id": shift_id}


def test_si_la_auditoria_falla_la_venta_no_queda_expirada_sin_rastro(conn, monkeypatch):
    import backend.application.sales.use_cases.suspension_sweep_use_cases as sweep_mod

    sale_id, _cashier, _branch = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_id, hours_ago=9)
    handle = SaleRepository(conn).get(sale_id).inventory_reservation_id
    estado_antes = _reservation(conn, handle)["status"]
    assert estado_antes != "RELEASED"

    def _boom(*_a, **_k):
        raise RuntimeError("audit_logs no disponible")
    monkeypatch.setattr(sweep_mod, "record_sales_audit_entry", _boom)

    result = ExpireSuspendedSalesUseCase().sweep(conn)

    assert result.expired_sale_ids == ()
    assert [f.sale_id for f in result.failures] == [sale_id]
    # Todo se deshizo: sigue suspendida, con su reserva viva y sin evento.
    sale = SaleRepository(conn).get(sale_id)
    assert sale.status is SaleStatus.SUSPENDED
    assert sale.inventory_reservation_id == handle
    assert _reservation(conn, handle)["status"] == estado_antes
    assert conn.execute(
        "SELECT COUNT(*) FROM inventory_audit_log WHERE action='RELEASED'"
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM sales_outbox WHERE event_name='SALE_CANCELLED'"
    ).fetchone()[0] == 0

    # El siguiente barrido, ya con auditoría, la expira y deja la fila.
    monkeypatch.undo()
    assert ExpireSuspendedSalesUseCase().sweep(conn).expired_sale_ids == (sale_id,)
    assert _expiry_row(conn, sale_id)["usuario"] == SYSTEM_ACTOR


def test_la_cancelacion_manual_no_cambia_no_escribe_en_auditoria(conn):
    sale_id, cashier, _branch = _suspend_a_sale(conn)

    result = CancelSaleUseCase(_allow_all(), allow_all_inventory()).execute(
        conn, sale_id=sale_id, reason="cliente se fue", actor_user_id=cashier,
        operation_id=new_uuid())
    if not result.success:
        pytest.fail(result.message)

    assert SaleRepository(conn).get(sale_id).status is SaleStatus.CANCELLED
    assert _audit_rows(conn) == []
