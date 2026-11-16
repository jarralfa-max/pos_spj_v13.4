"""SDLC-CRM-002 — la anonimización alcanza los datos personales del cliente fuera
del maestro que nombra la evidencia (``clientes`` legacy, WhatsApp y ventas) y
conserva lo que exige la obligación fiscal.

Base con todas las migraciones y el presentador real (ver ``conftest``).
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from backend.shared.ids import new_uuid
from tests.integration.crm43.conftest import branch_id, new_customer, presenter_for

_NOW = "2026-11-01T10:00:00+00:00"
_PHONE = "+525512345678"


def _anonymize(conn, customer):
    owner, _ = presenter_for(conn, "system_owner")
    other_owner, _ = presenter_for(conn, "system_owner")
    request = owner.run("create_privacy_request", customer_id=customer,
                        request_type="ANONYMIZATION").entity_id
    owner.run("validate_privacy_request", request_id=request)
    owner.run("process_privacy_request", request_id=request)
    return other_owner.run("anonymize_customer", request_id=request, reason="ARCO")


def _legacy_id(conn, customer) -> str:
    legacy = conn.execute("SELECT legacy_customer_id FROM customers WHERE id=?",
                          (customer,)).fetchone()[0]
    if legacy:
        return legacy
    legacy = new_uuid()
    conn.execute("INSERT INTO clientes (id, nombre, telefono, email, rfc, direccion, notas)"
                 " VALUES (?,?,?,?,?,?,?)",
                 (legacy, "Juana Pérez", _PHONE, "juana@x.mx", "PEJJ800101AB1",
                  "Calle Luna 5", "prefiere entregas tarde"))
    conn.execute("UPDATE customers SET legacy_customer_id=? WHERE id=?", (legacy, customer))
    conn.commit()
    return legacy


def _seed_everywhere(conn, customer, legacy):
    branch = branch_id(conn)
    conn.execute("UPDATE clientes SET telefono=?, email=?, direccion=?, notas=? WHERE id=?",
                 (_PHONE, "juana@x.mx", "Calle Luna 5", "prefiere entregas tarde", legacy))
    # WhatsApp
    identity, number, conv = new_uuid(), new_uuid(), new_uuid()
    conn.execute("INSERT INTO whatsapp_identities (id, wa_id, normalized_phone, customer_id,"
                 " identity_status, first_seen_at, last_seen_at, created_at, updated_at)"
                 " VALUES (?,?,?,?,'RESOLVED',?,?,?,?)",
                 (identity, "5215512345678", _PHONE, customer, _NOW, _NOW, _NOW, _NOW))
    account = new_uuid()
    conn.execute("INSERT INTO whatsapp_business_accounts (id, provider, business_account_external_id,"
                 " display_name, status, created_at, updated_at)"
                 " VALUES (?,'META','ext','Negocio','ACTIVE',?,?)", (account, _NOW, _NOW))
    conn.execute("INSERT INTO whatsapp_channel_numbers (id, account_id, phone_number_external_id,"
                 " display_phone_number, normalized_phone_number, branch_id, channel_role, status,"
                 " timezone, locale, created_at, updated_at)"
                 " VALUES (?,?,?,?,?,?,'SALES','ACTIVE','America/Mexico_City','es_MX',?,?)",
                 (number, account, "pn", "+52 55 0000 0000", "+525500000000", branch, _NOW, _NOW))
    conn.execute("INSERT INTO whatsapp_conversations (id, identity_id, channel_number_id, branch_id,"
                 " state, context_json, context_version, opened_at, last_message_at, updated_at)"
                 " VALUES (?,?,?,?,'OPEN',?,1,?,?,?)",
                 (conv, identity, number, branch, '{"nombre": "Juana", "direccion": "Calle Luna 5"}',
                  _NOW, _NOW, _NOW))
    conn.execute("INSERT INTO whatsapp_delivery_requests (id, conversation_id, order_external_id,"
                 " address, customer_phone, status, created_at, updated_at)"
                 " VALUES (?,?,?,?,?,'PENDING',?,?)",
                 (new_uuid(), conv, new_uuid(), "Calle Luna 5", _PHONE, _NOW, _NOW))
    conn.execute("INSERT INTO whatsapp_outbox (id, message_id, conversation_id, channel_number_id,"
                 " destination_phone, payload_json, operation_id, status, created_at)"
                 " VALUES (?,?,?,?,?,?,?,'SENT',?)",
                 (new_uuid(), new_uuid(), conv, number, _PHONE, '{"text": "Hola Juana"}',
                  new_uuid(), _NOW))
    conn.execute("INSERT INTO pedidos_whatsapp (id, numero_whatsapp, cliente_id, cliente_nombre,"
                 " telefono_cliente, direccion_entrega, estado, total, sucursal_id)"
                 " VALUES (?,?,?,?,?,?,'entregado',100,?)",
                 (new_uuid(), _PHONE, legacy, "Juana Pérez", _PHONE, "Calle Luna 5", branch))
    # Venta legacy
    conn.execute("INSERT INTO ventas (id, folio, sucursal_id, cliente_id, total, direccion_entrega)"
                 " VALUES (?,?,?,?,100,?)",
                 (new_uuid(), "V-1", branch, legacy, "Calle Luna 5"))
    conn.commit()


def _values(conn, sql, *params):
    return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def test_personal_data_outside_the_master_is_scrubbed(conn):
    owner, _ = presenter_for(conn, "system_owner")
    customer = new_customer(owner, "Juana Pérez", phone_e164=_PHONE)
    legacy = _legacy_id(conn, customer)
    _seed_everywhere(conn, customer, legacy)

    result = _anonymize(conn, customer)
    assert result.success, result.message

    nombre, telefono, email, rfc, direccion, notas = _values(
        conn, "SELECT nombre, telefono, email, rfc, direccion, notas FROM clientes WHERE id=?",
        legacy)[0]
    assert (nombre, telefono, email, direccion, notas) == \
        ("Cliente anonimizado", None, None, None, None)
    assert rfc  # RFC: obligación fiscal, se conserva

    dump = "\n".join(str(v) for table in (
        "whatsapp_identities", "whatsapp_conversations", "whatsapp_delivery_requests",
        "whatsapp_outbox", "pedidos_whatsapp", "ventas") for v in _values(conn, f"SELECT * FROM {table}"))
    for secret in (_PHONE, "5512345678", "Juana", "Calle Luna", "juana@x.mx"):
        assert secret not in dump, f"{secret!r} sigue en claro"

    # Lo que sostiene la operación y la contabilidad se conserva.
    assert _values(conn, "SELECT folio, total FROM ventas") == [("V-1", 100)]
    assert result.data.get("erased"), "el resultado debe decir qué almacenes se trataron"
    assert result.data.get("retained"), "y cuáles se conservan y por qué"


def test_anonymization_without_other_stores_still_works(conn):
    owner, _ = presenter_for(conn, "system_owner")
    customer = new_customer(owner, "Solo maestro")
    assert _anonymize(conn, customer).success
