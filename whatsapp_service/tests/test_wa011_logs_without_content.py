"""SDLC-WA-011 — decisión del responsable del 2026-12-09.

Mensajes y bitácoras conservan valores separados (90 días ambos) con una
CONDICIÓN: las bitácoras del canal que se purgan con `log_retention_days`
(`wa_event_log`, `whatsapp_webhook_deliveries`) no guardan el contenido de los
mensajes ni datos personales — sólo identificadores, estados, tipos de evento
y errores. El teléfono va enmascarado (`***` + últimos 4).

Cada prueba recorre el código de producción que escribe en esas tablas con
textos centinela (nombre, dirección, texto libre, teléfono completo) y revisa
que no aparezcan en NINGUNA columna de NINGUNA fila.
"""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

NAME = "ZZCENTINELA Nombre Cliente"
ADDRESS = "ZZCENTINELA Calle Falsa 123"
TEXT = "ZZCENTINELA texto del cliente"
PRODUCT = "ZZCENTINELA Producto"
PHONE = "+52 1 55 9876 5432"
STAFF_PHONE = "+5215511117777"
MASKED = "***5432"

#: Fragmentos que delatarían el teléfono completo (con o sin formato).
_PHONE_LEAKS = ("9876 5432", "98765432", "5598765432", "5511117777")
_SENTINELS = ("ZZCENTINELA",) + _PHONE_LEAKS


def _erp_db():
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrate_channel_schema(conn)
    return conn


def _all_text(conn, table):
    rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    assert rows, f"{table} quedó vacía: la prueba no ejercitó la escritura"
    return "\n".join(str(value) for row in rows for value in tuple(row))


def _assert_no_content(conn, table):
    dump = _all_text(conn, table)
    leaked = [s for s in _SENTINELS if s in dump]
    assert not leaked, f"{table} guarda contenido o datos personales: {leaked}\n{dump}"
    return dump


# ── El filtro ────────────────────────────────────────────────────────────────

def test_redact_event_payload_keeps_ids_and_drops_content_without_mutating():
    from whatsapp_service.infrastructure.security.redaction import redact_event_payload

    data = {
        "venta_id": "v-1", "folio": "WA-1", "total": "10.00", "cliente_id": "c-1",
        "status": "entregado", "error": "timeout",
        "nombre": NAME, "cliente": NAME, "customer_name": NAME, "direccion": ADDRESS,
        "mensaje": TEXT, "notas": TEXT, "telefono": PHONE, "cliente_tel": PHONE,
        "phones": [STAFF_PHONE, PHONE],
        "items": [{"producto_id": "p-1", "cantidad": "2", "nombre": PRODUCT, "notas": TEXT}],
    }
    original = json.dumps(data, sort_keys=True)

    clean = redact_event_payload(data)

    assert json.dumps(data, sort_keys=True) == original  # no muta: la bandeja usa el original
    assert {k: clean[k] for k in ("venta_id", "folio", "total", "cliente_id", "status", "error")} == {
        "venta_id": "v-1", "folio": "WA-1", "total": "10.00", "cliente_id": "c-1",
        "status": "entregado", "error": "timeout"}
    assert clean["telefono"] == MASKED and clean["cliente_tel"] == MASKED
    assert clean["phones"] == ["***7777", MASKED]
    assert clean["items"] == [{"producto_id": "p-1", "cantidad": "2"}]
    for key in ("nombre", "cliente", "customer_name", "direccion", "mensaje", "notas"):
        assert key not in clean
    dump = json.dumps(clean)
    assert not [s for s in _SENTINELS if s in dump]


# ── wa_event_log: cada escritor de producción ────────────────────────────────

@pytest.mark.parametrize("event_type,payload", [
    # registro_flow.py: WA_CLIENTE_REGISTRADO
    ("WA_CLIENTE_REGISTRADO", {"cliente_id": "c-1", "nombre": NAME, "telefono": PHONE,
                               "aviso_version": "2026-11"}),
    # webhook/mercadopago.py: PAYMENT_RECEIVED / WA_ANTICIPO_PAGADO
    ("PAYMENT_RECEIVED", {"venta_id": "v-1", "folio": "WA-1", "monto": "50.00",
                          "metodo": "mercadopago", "referencia": "123", "telefono": PHONE}),
    ("WA_ANTICIPO_PAGADO", {"payment_id": "123", "monto": "50.00", "telefono": PHONE,
                            "folio": "WA-1"}),
    # business_orchestrator.py: PURCHASE_ORDER_CREATED (nombre del producto)
    ("PURCHASE_ORDER_CREATED", {"oc_id": "oc-1", "producto_id": "p-1", "nombre": PRODUCT,
                                "cantidad": "3", "venta_id": "v-1"}),
])
def test_emitter_never_stores_names_addresses_text_or_full_phones(event_type, payload):
    from whatsapp_service.erp.events import WAEventEmitter

    erp = _erp_db()
    WAEventEmitter(erp).emit(event_type, payload, sucursal_id="s-1")

    dump = _assert_no_content(erp, "wa_event_log")
    stored = json.loads(erp.execute("SELECT data_json FROM wa_event_log").fetchone()[0])
    if "telefono" in payload:
        assert stored["telefono"] == MASKED
    for key in ("venta_id", "folio", "cliente_id", "oc_id", "producto_id", "payment_id"):
        if key in payload:
            assert stored[key] == payload[key]
    assert event_type in dump


def test_delivery_flow_event_keeps_the_sale_and_a_masked_phone_only():
    from whatsapp_service.erp.events import WAEventEmitter
    from whatsapp_service.flows.delivery_flow import DeliveryBridge

    class _Delivery:
        def schedule(self, **kwargs):
            return True

    class _Erp:
        delivery = _Delivery()

    erp = _erp_db()
    ok = asyncio.run(DeliveryBridge(_Erp(), WAEventEmitter(erp)).crear_entrega(
        venta_id="v-9", direccion=ADDRESS, sucursal_id="s-1", cliente_phone=PHONE, notas=TEXT))

    assert ok is True
    _assert_no_content(erp, "wa_event_log")
    stored = json.loads(erp.execute(
        "SELECT data_json FROM wa_event_log WHERE event_type='WA_DELIVERY_CREADO'").fetchone()[0])
    assert stored["venta_id"] == "v-9" and stored["telefono"] == MASKED
    assert "direccion" not in stored


def test_orchestrator_order_events_and_staff_notification_carry_no_content():
    from whatsapp_service.erp.business_orchestrator import BusinessOrchestrator
    from whatsapp_service.erp.events import WAEventEmitter

    erp = _erp_db()

    class _Erp:
        db = erp

        def verificar_stock_items(self, items, sucursal_id):
            return []

        def calcular_anticipo_rules(self, cliente_id, total, items=None):
            return {"requiere": False}

        def programar_delivery(self, venta_id, direccion, fecha):
            return True

        def get_staff_phones(self, sucursal_id):
            return [STAFF_PHONE]

    BusinessOrchestrator(_Erp(), WAEventEmitter(erp), sucursal_id="s-1").procesar_pedido_wa(
        venta_id="v-7", folio="WA-7", total=Decimal("120.00"),
        cliente_id="c-7", items=[{"producto_id": "p-1", "nombre": PRODUCT, "cantidad": "1"}],
        tipo_entrega="domicilio", direccion=ADDRESS, fecha_entrega="2026-12-10")

    _assert_no_content(erp, "wa_event_log")
    types = {r[0] for r in erp.execute("SELECT event_type FROM wa_event_log")}
    assert {"SALE_CREATED", "DELIVERY_SCHEDULED", "WA_PEDIDO_CREADO", "STAFF_NOTIFICATION"} <= types
    staff = json.loads(erp.execute(
        "SELECT data_json FROM wa_event_log WHERE event_type='STAFF_NOTIFICATION'").fetchone()[0])
    assert staff["phones"] == ["***7777"] and staff["folio"] == "WA-7"
    assert "mensaje" not in staff


def _pos_db():
    erp = _erp_db()
    erp.execute("CREATE TABLE usuarios (id INTEGER PRIMARY KEY, usuario TEXT, nombre TEXT, rol TEXT,"
                " sucursal_id INTEGER, activo INTEGER)")
    erp.execute("INSERT INTO usuarios VALUES (1,'admin','Admin','admin',1,1)")
    erp.execute("CREATE TABLE notification_inbox (id TEXT NOT NULL PRIMARY KEY, empleado_id TEXT,"
                " tipo TEXT NOT NULL, titulo TEXT NOT NULL, cuerpo TEXT DEFAULT '',"
                " datos TEXT DEFAULT '{}', leido INTEGER DEFAULT 0, sucursal_id TEXT,"
                " created_at TEXT DEFAULT (datetime('now')), leido_at TEXT, dedupe_key TEXT,"
                " severity TEXT DEFAULT 'info')")
    return erp


@pytest.mark.parametrize("scheduled", [False, True])
def test_pos_notifier_log_has_no_customer_data_but_the_inbox_keeps_it(scheduled):
    from whatsapp_service.erp.pos_notifier import POSNotifier

    erp = _pos_db()
    kwargs = dict(venta_id="v-5", folio="WA-5", cliente_id="c-5", cliente_nombre=NAME,
                  total="99.00", sucursal_id=1, tipo_entrega="domicilio", direccion=ADDRESS,
                  items=[{"producto_id": "p-1", "nombre": PRODUCT, "cantidad": "1", "notas": TEXT}])
    notifier = POSNotifier(erp)
    if scheduled:
        notifier.notify_scheduled_whatsapp_order(scheduled_at="2026-12-10 10:00", **kwargs)
    else:
        notifier.notify_new_whatsapp_order(**kwargs)

    _assert_no_content(erp, "wa_event_log")
    stored = json.loads(erp.execute("SELECT data_json FROM wa_event_log LIMIT 1").fetchone()[0])
    assert (stored["sale_id"], stored["customer_id"], stored["delivery_type"]) == ("v-5", "c-5", "home_delivery")
    assert stored["items"] == [{"producto_id": "p-1", "cantidad": "1"}]
    # La bandeja del cajero es operativa, no una bitácora: conserva el cliente.
    assert NAME in _all_text(erp, "notification_inbox")


def test_adjustment_approval_event_masks_the_customer_phone():
    from whatsapp_service.erp.adjustment_approval import AdjustmentApprovalService

    erp = _erp_db()
    erp.executescript("""
        CREATE TABLE delivery_orders (id INTEGER PRIMARY KEY, folio TEXT, venta_id INTEGER, total REAL,
            cliente_tel TEXT, cliente_nombre TEXT, sucursal_id INTEGER DEFAULT 1,
            adjustment_pending INTEGER DEFAULT 1, adjustment_blocked_state TEXT DEFAULT 'en_ruta');
        CREATE TABLE delivery_items (id INTEGER PRIMARY KEY, delivery_id INTEGER, cantidad REAL,
            precio_unitario REAL, subtotal REAL, pending_prepared_qty REAL, pending_subtotal REAL,
            prepared_qty REAL, final_qty REAL, adjustment_status TEXT, adjustment_response TEXT,
            adjustment_responded_at TEXT, tolerance_exceeded INTEGER DEFAULT 1,
            adjustment_requested_at TEXT);
        CREATE TABLE ventas (id INTEGER PRIMARY KEY, total REAL);
    """)
    erp.execute("INSERT INTO ventas VALUES (10, 200)")
    erp.execute("INSERT INTO delivery_orders(id,folio,venta_id,total,cliente_tel,cliente_nombre,sucursal_id)"
                " VALUES (1,'DEL-1',10,200,?,?,1)", (PHONE, NAME))
    erp.execute("INSERT INTO delivery_items(delivery_id,cantidad,precio_unitario,subtotal,"
                "pending_prepared_qty,pending_subtotal,adjustment_status,adjustment_requested_at)"
                " VALUES (1,2.0,100,200,2.25,225,'pending_customer',datetime('now'))")
    erp.commit()

    out = AdjustmentApprovalService(erp).respond_latest_for_phone("5215598765432", accepted=True)

    assert out["ok"] is True
    _assert_no_content(erp, "wa_event_log")
    total_event = json.loads(erp.execute(
        "SELECT data_json FROM wa_event_log WHERE event_type='DELIVERY_TOTAL_UPDATED'").fetchone()[0])
    assert total_event["cliente_tel"] == MASKED and total_event["folio"] == "DEL-1"


def test_retention_purge_event_carries_counts_only():
    from datetime import datetime, timezone

    from whatsapp_service.application.message_retention_service import MessageRetentionService
    from whatsapp_service.domain.whatsapp.value_objects.message_retention_policy import (
        MessageRetentionPolicy,
    )
    from whatsapp_service.erp.events import WAEventEmitter

    erp = _erp_db()
    store = sqlite3.connect(":memory:")
    store.execute("CREATE TABLE message_log (id TEXT PRIMARY KEY, message_id TEXT, phone TEXT,"
                  " direction TEXT, content TEXT, timestamp TEXT)")
    store.execute("INSERT INTO message_log VALUES ('m','m',?, 'in', ?, '2020-01-01 00:00:00')", (PHONE, TEXT))
    store.commit()

    MessageRetentionService(conversation_db=store, erp_db=erp, events=WAEventEmitter(erp),
                            policy=MessageRetentionPolicy()).purge(now=datetime(2026, 12, 9, tzinfo=timezone.utc))

    _assert_no_content(erp, "wa_event_log")


# ── whatsapp_webhook_deliveries: sólo hash e ids del proveedor ───────────────

def test_webhook_delivery_ledger_stores_hash_and_provider_ids_never_the_body():
    from whatsapp_service.infrastructure.webhooks.delivery_ledger import (
        META, WebhookDeliveryLedger, meta_event_id,
    )

    body_obj = {"entry": [{"changes": [{"value": {
        "contacts": [{"profile": {"name": NAME}, "wa_id": "5215598765432"}],
        "messages": [{"id": "wamid.ABC", "from": "5215598765432",
                      "text": {"body": f"{TEXT} — {ADDRESS}"}}]}}]}]}
    body = json.dumps(body_obj).encode("utf-8")
    erp = _erp_db()

    delivery_id = WebhookDeliveryLedger(erp).claim(META, body, meta_event_id(body_obj))

    assert delivery_id
    dump = _assert_no_content(erp, "whatsapp_webhook_deliveries")
    assert "wamid.ABC" in dump


# ── Guardia: ningún escritor nuevo de las bitácoras sin revisión ─────────────

_SERVICE_ROOT = Path(__file__).resolve().parents[1]

#: Únicos escritores de producción revisados el 2026-12-09. Los dos primeros
#: pasan el payload por `redact_event_payload`; los otros escriben un
#: `json_object` de llaves fijas (ids, folios, importes, estado, teléfono
#: enmascarado). Un escritor nuevo debe revisarse y agregarse aquí.
_REVIEWED_WRITERS = {
    "wa_event_log": {
        "erp/events.py", "erp/pos_notifier.py", "erp/adjustment_approval.py",
        "router/delivery_router.py",
    },
    "whatsapp_webhook_deliveries": {"infrastructure/webhooks/delivery_ledger.py"},
}
_REDACTING_WRITERS = {"erp/events.py", "erp/pos_notifier.py"}


@pytest.mark.parametrize("table", sorted(_REVIEWED_WRITERS))
def test_only_reviewed_production_code_writes_the_channel_logs(table):
    pattern = re.compile(rf"INSERT\s+INTO\s+{table}\b", re.IGNORECASE)
    writers = set()
    for path in _SERVICE_ROOT.rglob("*.py"):
        rel = path.relative_to(_SERVICE_ROOT).as_posix()
        if rel.startswith("tests/") or "/tests/" in rel:
            continue
        if pattern.search(path.read_text(encoding="utf-8", errors="replace")):
            writers.add(rel)
    assert writers == _REVIEWED_WRITERS[table]


def test_payload_writers_go_through_the_redaction_filter():
    for rel in _REDACTING_WRITERS:
        source = (_SERVICE_ROOT / rel).read_text(encoding="utf-8")
        assert "redact_event_payload(" in source, rel
