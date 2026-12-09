"""La foto del ticket conserva los importes `Decimal` (integración ronda 4).

SDLC-CORE-006 (lote 29) hizo que el payload del ticket lleve `Decimal`; la foto
se guardaba con ``json.dumps(default=str)`` y la reimpresión salía con texto
(``'100.00'``) en lugar del `Decimal` original. La reimpresión debe ser el
ticket original.
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal

from backend.infrastructure.db.repositories.sales.receipt_snapshot_repository import (
    SaleReceiptSnapshotRepository,
    dumps_payload,
    loads_payload,
)

_DDL = """
CREATE TABLE sale_receipt_snapshots (
    id TEXT PRIMARY KEY, sale_id TEXT NOT NULL UNIQUE, document_type TEXT,
    template_version_id TEXT, layout_json TEXT, header_json TEXT, payload_json TEXT,
    logo_path TEXT, created_at TEXT)
"""


def _payload():
    return {
        "items": [{"nombre": "Pollo", "cantidad": Decimal("1.250"),
                   "precio_unitario": Decimal("100.00"), "total": Decimal("125.00")}],
        "totales": {"subtotal": Decimal("125.00"), "descuento": Decimal("0.00")},
        "pago": {"forma_pago": "CASH", "efectivo_recibido": Decimal("200"),
                 "cambio": Decimal("75.00")},
        "folio": "F-1", "puntos": 12, "reimpresion": False,
    }


def test_round_trip_keeps_decimal_values_and_types():
    payload = _payload()
    back = loads_payload(dumps_payload(payload))
    assert back == payload
    assert isinstance(back["items"][0]["cantidad"], Decimal)
    assert str(back["items"][0]["cantidad"]) == "1.250"
    assert isinstance(back["puntos"], int)


def test_repository_returns_the_original_payload():
    conn = sqlite3.connect(":memory:")
    conn.execute(_DDL)
    repo = SaleReceiptSnapshotRepository(conn)
    assert repo.save_if_absent("s1", {"layout_json": "{}", "payload": _payload()})
    assert repo.get("s1")["payload"] == _payload()


def test_snapshots_saved_before_the_change_read_as_before():
    conn = sqlite3.connect(":memory:")
    conn.execute(_DDL)
    old = {"totales": {"total_final": 100.0}, "items": [{"cantidad": 1.0}]}
    conn.execute(
        "INSERT INTO sale_receipt_snapshots (id, sale_id, layout_json, payload_json)"
        " VALUES ('x', 's-old', '{}', ?)", (json.dumps(old),))
    assert SaleReceiptSnapshotRepository(conn).get("s-old")["payload"] == old
