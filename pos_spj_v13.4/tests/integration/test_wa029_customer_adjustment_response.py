"""SDLC-WA-029: «acepto»/«rechazo» del cliente a un ajuste de peso se vuelve un
comando a Orders sobre `customer_orders` (no un UPDATE a `delivery_items`).

Decisión del responsable (2026-11-02): basta la aceptación del cliente hasta 500;
arriba, además un empleado con `CUSTOMER_APPROVAL_OVERRIDE`. Valor configurable.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from backend.domain.orders_delivery.policies.catch_weight_adjustment_policy import (
    CatchWeightAdjustmentPolicy,
)
from backend.domain.orders_delivery.value_objects.order_quantity import OrderQuantity
from backend.infrastructure.db.repositories.orders_delivery.customer_order_repository import (
    CustomerOrderRepository,
)
from backend.shared.ids import new_uuid
from tests.integration.crm43.conftest import add_product
from tests.integration.test_wa003_whatsapp_channel_api import (  # noqa: F401 (fixtures)
    _pedido,
    _post,
    env,
    template,
)

TEL = "+525512345678"
RUTA = "/api/v1/pedidos/ajuste-peso/respuesta"


def _pedido_con_ajuste(conn, client, kid, secret, preparado: str) -> str:
    producto = add_product(conn, "Arrachera", "250.00")
    pedido = _post(client, "/api/v1/pedidos", _pedido(conn, producto), kid, secret).json()
    repo = CustomerOrderRepository(conn)
    orden = repo.get(pedido["pedido_id"])
    linea = orden.lines[0]
    linea.prepared_quantity = OrderQuantity(Decimal(preparado), "PZA")
    orden.apply_weight_evaluation(line_id=linea.id, evaluation=CatchWeightAdjustmentPolicy.evaluate(
        requested_amount=Decimal("2"), prepared_amount=Decimal(preparado),
        unit_price=linea.unit_price_snapshot, tolerance_pct=Decimal("5")))
    repo.save(orden)
    conn.commit()
    return orden.id


def _estado_linea(conn, order_id):
    return conn.execute("SELECT status FROM customer_order_lines WHERE order_id=?",
                        (order_id,)).fetchone()[0]


def test_small_adjustment_accepted_by_the_customer_is_applied_in_orders(env):
    conn, client, kid, secret = env
    oid = _pedido_con_ajuste(conn, client, kid, secret, "3")      # diferencia 250
    resp = _post(client, RUTA, {"operation_id": new_uuid(), "telefono": TEL, "acepta": True},
                 kid, secret)
    assert resp.status_code == 200, resp.text
    assert resp.json()["resultado"] == "ACCEPTED"
    assert _estado_linea(conn, oid) == "PREPARED"
    assert conn.execute("SELECT customer_approval_status FROM customer_orders WHERE id=?",
                        (oid,)).fetchone()[0] != "PENDING"


def test_adjustment_above_500_needs_staff_after_the_customer(env):
    conn, client, kid, secret = env
    oid = _pedido_con_ajuste(conn, client, kid, secret, "5")      # diferencia 750
    resp = _post(client, RUTA, {"operation_id": new_uuid(), "telefono": TEL, "acepta": True},
                 kid, secret)
    assert resp.json()["resultado"] == "PENDING_STAFF_APPROVAL"
    assert _estado_linea(conn, oid) == "PENDING_CUSTOMER_APPROVAL"
    rastro = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE accion=?",
                          ("CUSTOMER_ADJUSTMENT_ACCEPTED_PENDING_STAFF",)).fetchone()[0]
    assert rastro == 1


def test_threshold_is_configurable_per_branch(env):
    conn, client, kid, secret = env
    oid = _pedido_con_ajuste(conn, client, kid, secret, "5")
    sucursal = conn.execute("SELECT branch_id FROM customer_orders WHERE id=?", (oid,)).fetchone()[0]
    conn.execute("INSERT INTO orders_delivery_settings (id, branch_id, setting_key, setting_value,"
                 " updated_at) VALUES (?,?,?,?,datetime('now'))",
                 (new_uuid(), sucursal, "customer_adjustment_self_approval_max", "1000"))
    conn.commit()
    resp = _post(client, RUTA, {"operation_id": new_uuid(), "telefono": TEL, "acepta": True},
                 kid, secret)
    assert resp.json()["resultado"] == "ACCEPTED"


def test_rejection_is_applied_and_attributed_to_the_channel(env):
    conn, client, kid, secret = env
    oid = _pedido_con_ajuste(conn, client, kid, secret, "5")
    resp = _post(client, RUTA, {"operation_id": new_uuid(), "telefono": TEL, "acepta": False},
                 kid, secret)
    assert resp.json()["resultado"] == "REJECTED"
    assert _estado_linea(conn, oid) == "REJECTED"


def test_other_phone_does_not_answer_someone_elses_adjustment(env):
    conn, client, kid, secret = env
    _pedido_con_ajuste(conn, client, kid, secret, "3")
    resp = _post(client, RUTA, {"operation_id": new_uuid(), "telefono": "+525599999999",
                                "acepta": True}, kid, secret)
    assert resp.status_code == 404
