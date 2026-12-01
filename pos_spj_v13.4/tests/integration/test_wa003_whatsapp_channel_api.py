"""SDLC-WA-003: el canal WhatsApp crea pedidos y cotizaciones por un contrato del
ERP que existe, firmado con la identidad de servicio (SDLC-WA-009).

Antes el bridge llamaba `/api/v1/pedidos` y `/api/v1/cotizaciones`, que el ERP no
montaba: en producción ningún pedido por WhatsApp podía crearse.
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.application.whatsapp_channel.workflow import WhatsAppChannelWorkflow
from backend.security.service_identity import ServiceIdentityAdmin, SqliteServiceIdentityRepository
from backend.shared.ids import new_uuid
from backend.shared.security import service_signature as sig
from tests.integration.crm43.conftest import add_product, branch_id


class _Secrets:
    def __init__(self):
        self.values = {}

    def set_secret(self, name, value):
        self.values[name] = value

    def get_secret(self, name):
        return self.values.get(name)


@pytest.fixture(scope="module")
def template():
    from migrations import engine

    conn = sqlite3.connect(":memory:")
    engine.up(conn)
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def env(template, tmp_path):
    conn = sqlite3.connect(tmp_path / "erp.db", check_same_thread=False)
    template.backup(conn)
    conn.row_factory = sqlite3.Row
    secretos = _Secrets()
    kid, secret = ServiceIdentityAdmin(SqliteServiceIdentityRepository(conn), secretos).issue_key(
        "whatsapp-channel", actor="test")
    app = create_app()
    app.state.whatsapp_channel_workflow = WhatsAppChannelWorkflow(conn, secretos)
    yield conn, TestClient(app), kid, secret
    conn.close()


def _post(client, path, payload, kid, secret, **firma):
    body = json.dumps(payload).encode()
    headers = sig.signed_headers(method="POST", path=path, body=body,
                                 service_id="whatsapp-channel", key_id=kid, secret=secret,
                                 **firma)
    headers["Content-Type"] = "application/json"
    return client.post(path, content=body, headers=headers)


def _pedido(conn, producto, **extra):
    return {"operation_id": new_uuid(), "sucursal_id": branch_id(conn), "tipo_entrega": "sucursal",
            "items": [{"producto_id": producto, "cantidad": "2", "precio_unitario": "1.00"}],
            "contacto_nombre": "Ana", "contacto_telefono": "+525512345678", **extra}


def test_channel_creates_an_order_in_customer_orders_priced_by_the_server(env):
    conn, client, kid, secret = env
    producto = add_product(conn, "Arrachera", "250.00")
    resp = _post(client, "/api/v1/pedidos", _pedido(conn, producto), kid, secret)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    fila = conn.execute("SELECT channel, created_by_user_id, grand_total FROM customer_orders"
                        " WHERE id=?", (data["pedido_id"],)).fetchone()
    identidad = conn.execute("SELECT id FROM service_identities WHERE service_code="
                             "'whatsapp-channel'").fetchone()[0]
    assert fila["channel"] == "WHATSAPP"
    assert fila["created_by_user_id"] == identidad        # auditado como el canal
    assert Decimal(data["total"]) == Decimal("500.00")    # precio del ERP, no el del canal
    assert Decimal(data["items"][0]["precio_unitario"]) == Decimal("250.00")


def test_same_operation_id_is_idempotent(env):
    conn, client, kid, secret = env
    producto = add_product(conn, "Chorizo", "90.00")
    payload = _pedido(conn, producto)
    uno = _post(client, "/api/v1/pedidos", payload, kid, secret).json()
    dos = _post(client, "/api/v1/pedidos", payload, kid, secret).json()
    assert uno["pedido_id"] == dos["pedido_id"]
    assert conn.execute("SELECT COUNT(*) FROM customer_orders").fetchone()[0] == 1


def test_unsigned_request_is_rejected(env):
    conn, client, _kid, _secret = env
    resp = client.post("/api/v1/pedidos", json=_pedido(conn, new_uuid()))
    assert resp.status_code == 401
    assert conn.execute("SELECT COUNT(*) FROM customer_orders").fetchone()[0] == 0


def test_legacy_customer_is_bridged_to_the_customer_master(env):
    conn, client, kid, secret = env
    legacy = new_uuid()
    conn.execute("INSERT INTO clientes (id, nombre, telefono, activo) VALUES (?,?,?,1)",
                 (legacy, "Juan WhatsApp", "+525511112222"))
    conn.commit()
    producto = add_product(conn, "Pollo", "70.00")
    data = _post(client, "/api/v1/pedidos", _pedido(conn, producto, cliente_id=legacy),
                 kid, secret).json()
    cliente = conn.execute("SELECT customer_id FROM customer_orders WHERE id=?",
                           (data["pedido_id"],)).fetchone()[0]
    puente = conn.execute("SELECT id FROM customers WHERE legacy_customer_id=?",
                          (legacy,)).fetchone()[0]
    assert cliente == puente


def test_channel_without_the_permission_gets_403(env):
    conn, client, kid, secret = env
    conn.execute("UPDATE service_identities SET permissions_json='[]'")
    conn.commit()
    producto = add_product(conn, "Costilla", "180.00")
    resp = _post(client, "/api/v1/pedidos", _pedido(conn, producto), kid, secret)
    assert resp.status_code == 403
    assert conn.execute("SELECT COUNT(*) FROM customer_orders").fetchone()[0] == 0


def test_channel_creates_a_quote_through_quotes(env):
    conn, client, kid, secret = env
    legacy = new_uuid()
    conn.execute("INSERT INTO clientes (id, nombre, telefono, activo) VALUES (?,?,?,1)",
                 (legacy, "Restaurante El Sol", "+525533334444"))
    conn.commit()
    producto = add_product(conn, "Refresco", "20.00")
    payload = {"operation_id": new_uuid(), "sucursal_id": branch_id(conn), "cliente_id": legacy,
               "items": [{"producto_id": producto, "cantidad": "10", "precio_unitario": "1"}]}
    resp = _post(client, "/api/v1/cotizaciones", payload, kid, secret)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert Decimal(data["total"]) == Decimal("200.00")
    assert conn.execute("SELECT COUNT(*) FROM quotes WHERE id=?",
                        (data["cotizacion_id"],)).fetchone()[0] == 1


def test_unknown_customer_id_is_rejected_without_creating_customers(env):
    conn, client, kid, secret = env
    antes = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    producto = add_product(conn, "Pollo", "70.00")
    resp = _post(client, "/api/v1/pedidos", _pedido(conn, producto, cliente_id=new_uuid()),
                 kid, secret)
    assert resp.status_code == 400
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == antes


def test_zero_customer_from_the_flow_means_no_customer(env):
    conn, client, kid, secret = env
    producto = add_product(conn, "Pollo", "70.00")
    resp = _post(client, "/api/v1/pedidos", _pedido(conn, producto, cliente_id="0"), kid, secret)
    assert resp.status_code == 200, resp.text
    assert conn.execute("SELECT customer_id FROM customer_orders").fetchone()[0] is None

