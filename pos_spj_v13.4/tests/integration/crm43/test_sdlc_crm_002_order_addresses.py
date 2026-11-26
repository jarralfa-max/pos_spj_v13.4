"""SDLC-CRM-002, decisión del responsable 2026-11-19 («solo direcciones»): la
anonimización borra también el domicilio de entrega de los pedidos del cliente
(``order_addresses``). Nombre y teléfono de contacto del pedido no se tocan."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from backend.shared.ids import new_uuid
from tests.integration.crm43.conftest import branch_id, new_customer, presenter_for

_NOW = "2026-11-01T10:00:00+00:00"


def _anonymize(conn, customer):
    owner, _ = presenter_for(conn, "system_owner")
    other_owner, _ = presenter_for(conn, "system_owner")
    request = owner.run("create_privacy_request", customer_id=customer,
                        request_type="ANONYMIZATION").entity_id
    owner.run("validate_privacy_request", request_id=request)
    owner.run("process_privacy_request", request_id=request)
    return other_owner.run("anonymize_customer", request_id=request, reason="ARCO")


def test_order_delivery_addresses_are_scrubbed(conn):
    owner, _ = presenter_for(conn, "system_owner")
    customer = new_customer(owner, "Rosa Méndez")
    other = new_customer(owner, "Otro cliente")
    orders = {}
    conn.execute("PRAGMA foreign_keys=OFF")
    for who in (customer, other):
        order, address = new_uuid(), new_uuid()
        conn.execute("INSERT INTO customer_orders (id, order_number, branch_id, channel, order_type,"
                     " fulfillment_type, customer_id, contact_name, contact_phone, status,"
                     " currency_code, subtotal, grand_total, delivery_address_id, operation_id,"
                     " created_at, updated_at) VALUES (?,?,?,'WHATSAPP','DELIVERY','DELIVERY',?,"
                     "'Rosa','+525511112222','DELIVERED','MXN','100','100',?,?,?,?)",
                     (order, f"P-{order[-4:]}", branch_id(conn), who, address, new_uuid(),
                      _NOW, _NOW))
        conn.execute("INSERT INTO order_addresses (id, order_id, recipient_name, recipient_phone,"
                     " street, exterior_number, neighborhood, postal_code, \"references\","
                     " latitude, longitude, created_at, updated_at)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (address, order, "Rosa Méndez", "+525511112222", "Calle Sol", "12",
                      "Centro", "06000", "portón azul", 19.4, -99.1, _NOW, _NOW))
        orders[who] = order
    conn.commit()

    assert _anonymize(conn, customer).success

    row = conn.execute("SELECT street, exterior_number, neighborhood, postal_code,"
                       " \"references\", latitude, longitude FROM order_addresses"
                       " WHERE order_id=?", (orders[customer],)).fetchone()
    assert tuple(row) == ("Anonimizado", "", None, "06000", None, None, None)
    untouched = conn.execute("SELECT street FROM order_addresses WHERE order_id=?",
                             (orders[other],)).fetchone()[0]
    assert untouched == "Calle Sol"
    # «Solo direcciones»: el contacto del pedido se conserva.
    assert conn.execute("SELECT contact_name FROM customer_orders WHERE id=?",
                        (orders[customer],)).fetchone()[0] == "Rosa"
