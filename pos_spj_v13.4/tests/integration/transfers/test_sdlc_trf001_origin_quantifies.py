"""SDLC-TRF-001 — «El origen siempre debe cuantificar la mercancía antes de salir;
de lo contrario no sale y no se acepta» (decisión del responsable 2026-11-20).

Un producto de peso variable (piezas + kg) no se despacha sin peso del origen,
y una línea que salió sin cuantificar no se recibe: el peso de destino ya no se
acepta tal cual.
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
from tests.integration.transfers.test_transfer_full_cycle_32cfbf import _ciclo


@pytest.fixture
def mundo():
    conn = build_db()
    create_transfers_schema(conn)
    origen, destino = Planta(conn), Planta(conn)
    canal = origen.producto("Canal por pieza")
    lote = origen.existencia(canal, "5", lote="L-PLANTA")
    yield conn, origen, destino, canal, lote
    conn.close()


def _preparada(conn, origen, destino, producto, cantidad="1"):
    f, ciclo = _ciclo(conn)
    pide, aprueba, prepara = (new_uuid() for _ in range(3))
    tid = f.create_transfer_request().execute(CreateTransferRequestCommand(
        requested_by_user_id=pide, operation_id=new_uuid(),
        transfer_type=TransferType.BRANCH_TO_BRANCH,
        origin_node=TransferNode(TransferNodeType.BRANCH, branch_id=origen.branch),
        destination_node=TransferNode(TransferNodeType.BRANCH, branch_id=destino.branch),
        lines=(TransferRequestLineCommand(product_id=producto, unit_id=KG,
                                          requested_quantity=Decimal(cantidad)),))).transfer_id
    assert ciclo.submit(tid, pide)[0]
    assert ciclo.approve(tid, aprueba)[0]
    assert ciclo.prepare(tid, prepara)[0]
    return ciclo, tid


def _peso_variable(conn, producto):
    conn.execute("UPDATE products SET catch_weight_enabled=1 WHERE id=?", (producto,))


def test_peso_variable_sin_peso_del_origen_no_sale(mundo):
    conn, origen, destino, canal, _lote = mundo
    _peso_variable(conn, canal)
    ciclo, tid = _preparada(conn, origen, destino, canal)

    ok, mensaje, _ = ciclo.dispatch(tid, new_uuid(), verifier_user_id=new_uuid())

    assert ok is False and "pes" in mensaje.lower()
    assert ciclo.detail(tid)["shipments"] == []


def test_peso_variable_cuantificado_sale_y_se_recibe(mundo):
    conn, origen, destino, canal, lote = mundo
    _peso_variable(conn, canal)
    ciclo, tid = _preparada(conn, origen, destino, canal)
    linea = ciclo.detail(tid)["lines"][0]
    assert linea["catch_weight"] is True

    ok, mensaje, _ = ciclo.dispatch(tid, new_uuid(), verifier_user_id=new_uuid(),
                                   weights={linea["line_id"]: Decimal("100.250")})
    assert ok, mensaje
    (envio,) = ciclo.detail(tid)["shipments"]

    ok, mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": linea["line_id"], "quantity": "1", "accepted": True, "lot_id": lote,
         "pieces": "1", "weight": "100.250"}])
    assert ok, mensaje


def test_linea_que_salio_sin_cuantificar_no_se_acepta(mundo):
    """El perfil cambió a peso variable con la mercancía ya en tránsito sin peso."""
    conn, origen, destino, canal, lote = mundo
    ciclo, tid = _preparada(conn, origen, destino, canal)
    assert ciclo.dispatch(tid, new_uuid(), verifier_user_id=new_uuid())[0]
    _peso_variable(conn, canal)
    (envio,) = ciclo.detail(tid)["shipments"]
    linea = envio["pending_lines"][0]["line_id"]

    ok, mensaje, _ = ciclo.receive(tid, new_uuid(), envio["shipment_id"], [
        {"line_id": linea, "quantity": "1", "accepted": True, "lot_id": lote,
         "pieces": "1", "weight": "100"}])

    assert ok is False and "origen" in mensaje.lower()
