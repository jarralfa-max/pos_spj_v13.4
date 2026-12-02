"""SDLC-WA-003: el bridge escribe pedidos y cotizaciones SÓLO por el contrato del
ERP (`/api/v1/pedidos`, `/api/v1/cotizaciones`), con un solo camino por operación.

* sin API configurada no hay respaldo SQLite que inserte en `ventas`/`cotizaciones`
  (antes con `lastrowid` como identidad y PK TEXT sin id);
* el canal no manda precio: tarifica el ERP; el id es el UUIDv7 del dueño;
* tras un PATCH exitoso los gateways no vuelven a escribir `ventas` por SQLite;
* `ERPBridge.create` ya no está definido dos veces (pedido vs. cotización).
"""
from __future__ import annotations

import asyncio
import json
import sqlite3

import httpx
import pytest

from whatsapp_service.erp.bridge import ERPBridge
from whatsapp_service.infrastructure.erp_clients.erp_bridge_clients import (
    ErpBridgeOrdersApiClient,
    ErpBridgeQuotesApiClient,
)

PEDIDO = "01938a6e-0000-7000-8000-000000000001"


def _db(tmp_path):
    path = tmp_path / "erp.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE ventas (id TEXT PRIMARY KEY, folio TEXT, estado TEXT,"
                 " tipo_entrega TEXT, direccion_entrega TEXT, fecha_entrega_programada TEXT)")
    conn.execute("CREATE TABLE cotizaciones (id TEXT PRIMARY KEY, folio TEXT)")
    conn.execute("CREATE TABLE clientes (id TEXT PRIMARY KEY, nombre TEXT)")
    conn.commit()
    conn.close()
    return str(path)


def _bridge(tmp_path, monkeypatch, respuesta):
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(200, json=respuesta)

    monkeypatch.setattr("whatsapp_service.config.settings.get_erp_api_key_id", lambda: "kid")
    bridge = ERPBridge(_db(tmp_path), api_url="http://erp.test", api_key="s3cret")
    bridge._transport = httpx.MockTransport(handler)
    return bridge, vistos


def test_without_api_no_sqlite_order_is_written(tmp_path):
    bridge = ERPBridge(_db(tmp_path))
    assert not bridge._use_api
    with pytest.raises(RuntimeError):
        bridge.crear_pedido_wa([{"producto_id": "p1", "nombre": "x", "cantidad": 1,
                                 "precio_unitario": 10}], "c1", "s1", "sucursal")
    with pytest.raises(RuntimeError):
        bridge.crear_cotizacion_wa([{"producto_id": "p1", "nombre": "x", "cantidad": 1,
                                     "precio_unitario": 10}], "c1", "s1")
    assert bridge.db.execute("SELECT COUNT(*) FROM ventas").fetchone()[0] == 0
    assert bridge.db.execute("SELECT COUNT(*) FROM cotizaciones").fetchone()[0] == 0


def test_order_goes_to_the_erp_contract_without_price_and_keeps_its_uuid(tmp_path, monkeypatch):
    bridge, vistos = _bridge(tmp_path, monkeypatch, {
        "pedido_id": PEDIDO, "folio": PEDIDO, "total": "500.00", "estado": "DRAFT",
        "items": [{"producto_id": "p1", "cantidad": "2", "precio_unitario": "250.00",
                   "subtotal": "500.00"}]})
    monkeypatch.setattr(bridge, "_notify_pos_new_order", lambda **_k: None)
    r = bridge.crear_pedido_wa([{"producto_id": "p1", "nombre": "x", "cantidad": 2,
                                 "precio_unitario": 1}], "c1", "s1", "sucursal")
    enviado = json.loads(vistos[0].content)
    assert vistos[0].url.path == "/api/v1/pedidos"
    assert enviado["operation_id"]
    assert all("precio_unitario" not in it for it in enviado["items"])
    assert r["venta_id"] == PEDIDO and str(r["total"]) == "500.00"
    assert bridge.db.execute("SELECT COUNT(*) FROM ventas").fetchone()[0] == 0


def test_quote_goes_to_the_erp_contract(tmp_path, monkeypatch):
    bridge, vistos = _bridge(tmp_path, monkeypatch, {
        "cotizacion_id": PEDIDO, "folio": "COT-1", "total": "200.00",
        "valid_until": "2026-12-07", "items": []})
    r = bridge.crear_cotizacion_wa([{"producto_id": "p1", "nombre": "x", "cantidad": 10,
                                     "precio_unitario": 1}], "c1", "s1")
    assert vistos[0].url.path == "/api/v1/cotizaciones"
    assert r["cotizacion_id"] == PEDIDO and r["folio"] == "COT-1"


def test_delivery_patch_success_does_not_also_write_ventas(tmp_path, monkeypatch):
    bridge, _ = _bridge(tmp_path, monkeypatch, {"ok": True})
    bridge.db.execute("INSERT INTO ventas (id, folio) VALUES ('v1','F')")
    bridge.db.commit()
    assert bridge.programar_delivery("v1", "Calle 1") is True
    assert bridge.db.execute("SELECT direccion_entrega FROM ventas").fetchone()[0] is None


def test_api_clients_call_the_right_bridge_operation():
    class _Bridge:
        def __init__(self):
            self.calls = []

        def crear_pedido_wa(self, **kw):
            self.calls.append("pedido")
            return {"venta_id": "o1", "folio": "F1", "total": "1"}

        def crear_cotizacion_wa(self, **kw):
            self.calls.append("cotizacion")
            return {"cotizacion_id": "q1", "folio": "C1", "total": "1",
                    "valid_until": "2026-12-07"}

    b = _Bridge()
    orden = asyncio.run(ErpBridgeOrdersApiClient(b).create(
        items=[], customer_id="c", branch_id="s", tipo_entrega="sucursal"))
    cot = asyncio.run(ErpBridgeQuotesApiClient(b).create(items=[], customer_id="c",
                                                         sucursal_id="s"))
    assert b.calls == ["pedido", "cotizacion"]
    assert orden.external_id == "o1" and cot.external_id == "q1"
    assert cot.valid_until == "2026-12-07"
