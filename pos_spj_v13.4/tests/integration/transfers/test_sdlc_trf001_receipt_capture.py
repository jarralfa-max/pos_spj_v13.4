"""SDLC-TRF-001 — la recepción por la pantalla captura peso neto, piezas, lote,
caducidad y temperatura según el perfil del producto; los perfiles, la cadena de
frío y la retención de calidad están inyectados; reintentar la misma recepción
(mismo ``operation_id``) no duplica la entrada.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.application.transfers.commands.transfer_request_commands import (
    CreateTransferRequestCommand,
    TransferRequestLineCommand,
)
from backend.domain.transfers.enums import TransferNodeType, TransferType
from backend.domain.transfers.value_objects.transfer_node import TransferNode
from backend.infrastructure.db.schema.transfers_schema import create_transfers_schema
from backend.shared.ids import new_uuid
from tests.integration.meat_processing._generic_plant import KG, Planta, build_db
from tests.integration.transfers.test_transfer_full_cycle_32cfbf import _ciclo, _saldo


@pytest.fixture
def mundo():
    conn = build_db()
    create_transfers_schema(conn)
    origen, destino = Planta(conn), Planta(conn)
    canal = origen.producto("Canal de res")
    lote = origen.existencia(canal, "300", lote="L-PLANTA", vence="2099-12-31")
    yield conn, origen, destino, canal, lote
    conn.close()


def _en_transito(conn, origen, destino, producto, kg, weight=None):
    f, ciclo = _ciclo(conn)
    pide, aprueba, prepara, despacha, verifica = (new_uuid() for _ in range(5))
    tid = f.create_transfer_request().execute(CreateTransferRequestCommand(
        requested_by_user_id=pide, operation_id=new_uuid(),
        transfer_type=TransferType.BRANCH_TO_BRANCH,
        origin_node=TransferNode(TransferNodeType.BRANCH, branch_id=origen.branch),
        destination_node=TransferNode(TransferNodeType.BRANCH, branch_id=destino.branch),
        lines=(TransferRequestLineCommand(product_id=producto, unit_id=KG,
                                          requested_quantity=Decimal(kg)),))).transfer_id
    assert ciclo.submit(tid, pide)[0]
    assert ciclo.approve(tid, aprueba)[0]
    assert ciclo.prepare(tid, prepara)[0]
    pesos = ({l["line_id"]: Decimal(weight) for l in ciclo.detail(tid)["lines"]}
             if weight else None)
    ok, mensaje, _ = ciclo.dispatch(tid, despacha, verifier_user_id=verifica, weights=pesos)
    assert ok, mensaje
    (envio,) = ciclo.detail(tid)["shipments"]
    return ciclo, tid, envio


def _entradas(conn, producto):
    return conn.execute(
        "SELECT l.quantity, l.weight, l.lot_id, l.to_status FROM inventory_ledger m"
        " JOIN inventory_ledger_lines l ON l.movement_id = m.id"
        " WHERE m.movement_type = 'TRANSFER_RECEIPT' AND l.product_id = ?",
        (producto,)).fetchall()


def test_canal_de_100_kg_planta_a_pos_completa_y_con_reintento(mundo):
    conn, origen, destino, canal, lote = mundo
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "100")
    (pendiente,) = envio["pending_lines"]
    assert pendiente["lots"] == [{"lot_id": lote, "lot_code": "L-PLANTA",
                                  "expires_on": "2099-12-31"}]
    renglon = [{"line_id": pendiente["line_id"], "quantity": "100", "accepted": True,
                "lot_id": lote, "expires_on": "2099-12-31"}]
    op = new_uuid()

    assert ciclo.receive(tid, new_uuid(), envio["shipment_id"], renglon, operation_id=op)[0]
    ok, mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], renglon,
                                   operation_id=op)

    assert ok, mensaje
    assert [(Decimal(q), l) for q, _w, l, _s in _entradas(conn, canal)] == [
        (Decimal("100"), lote)]
    assert _saldo(conn, canal, destino.branch) == Decimal("100")
    assert ciclo.detail(tid)["status"] == "RECEIVED"


def test_recepcion_parcial_por_peso(mundo):
    conn, origen, destino, canal, _lote = mundo
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "100")
    linea = envio["pending_lines"][0]["line_id"]

    assert ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": linea, "quantity": "60", "accepted": True}])[0]

    assert _saldo(conn, canal, destino.branch) == Decimal("60")
    assert ciclo.detail(tid)["status"] != "RECEIVED"


def test_producto_con_lote_exige_lote(mundo):
    conn, origen, destino, canal, lote = mundo
    conn.execute("UPDATE products SET lot_controlled=1 WHERE id=?", (canal,))
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "10")
    linea = envio["pending_lines"][0]
    assert linea["lot_required"] is True
    sin_lote = [{"line_id": linea["line_id"], "quantity": "10", "accepted": True}]

    ok, _mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], sin_lote)

    assert ok is False and _entradas(conn, canal) == []


def test_temperatura_fuera_de_rango_queda_retenida_no_disponible(mundo):
    conn, origen, destino, canal, lote = mundo
    conn.execute("INSERT INTO product_quality_profiles (product_id, temperature_required)"
                 " VALUES (?, 1)", (canal,))
    conn.execute("INSERT INTO product_logistics_profiles (product_id, transport_temp_min,"
                 " transport_temp_max) VALUES (?, '0', '4')", (canal,))
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "10")
    linea = envio["pending_lines"][0]
    assert linea["temperature_required"] is True

    ok, mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": linea["line_id"], "quantity": "10", "accepted": True, "lot_id": lote,
         "temperature": "9.5"}])

    assert ok, mensaje
    assert _saldo(conn, canal, destino.branch) == Decimal("0")
    assert _saldo(conn, canal, destino.branch, "PENDING_INSPECTION") == Decimal("10")


def test_peso_variable_captura_piezas_y_peso_neto(mundo):
    """Canal entera por pieza: 1 pieza, 100 kg netos observados en destino."""
    conn, origen, destino, canal, lote = mundo
    conn.execute("UPDATE products SET catch_weight_enabled=1 WHERE id=?", (canal,))
    ciclo, tid, envio = _en_transito(conn, origen, destino, canal, "1", weight="100.250")
    linea = envio["pending_lines"][0]
    assert linea["catch_weight"] is True
    sin_peso = [{"line_id": linea["line_id"], "quantity": "1", "accepted": True,
                 "lot_id": lote}]
    assert ciclo.receive(tid, new_uuid(), envio["shipment_id"], sin_peso)[0] is False

    ok, mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": linea["line_id"], "quantity": "1", "accepted": True, "lot_id": lote,
         "pieces": "1", "weight": "100.250"}])

    assert ok, mensaje
    ((q, w, l, _s),) = _entradas(conn, canal)
    assert (Decimal(q), Decimal(w), l) == (Decimal("1"), Decimal("100.250"), lote)


@pytest.fixture(scope="module")
def app():
    from PyQt5.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def test_el_dialogo_pide_peso_y_piezas_al_peso_variable(app):
    from frontend.desktop.modules.transfers.dialogs.cycle_dialogs import ReceiveTransferDialog

    lote = {"lot_id": new_uuid(), "lot_code": "L-1", "expires_on": "2099-01-01"}
    dialogo = ReceiveTransferDialog(detail={"number": "TRF-1", "cold_chain": False}, shipment={
        "number": "E1", "pending_lines": [{
            "line_id": "l1", "product_name": "Canal", "pending": Decimal("1"),
            "catch_weight": True, "lot_required": True, "expiration_required": True,
            "temperature_required": False, "lots": [lote]}]})
    campos = dialogo._campos["l1"]
    campos["cantidad"].set_decimal(Decimal("1"))
    assert "peso neto" in dialogo.problem()
    campos["peso"].set_decimal(Decimal("100.25"))
    campos["piezas"].set_decimal(Decimal("1"))
    assert dialogo.problem() is None
    (fila,) = dialogo.lines()
    assert fila["weight"] == Decimal("100.25") and fila["pieces"] == Decimal("1")
    assert fila["lot_id"] == lote["lot_id"] and fila["expires_on"] == "2099-01-01"
    assert dialogo.operation_id == dialogo.operation_id and len(dialogo.operation_id) == 36
