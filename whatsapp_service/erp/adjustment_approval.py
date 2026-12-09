# erp/adjustment_approval.py — Aceptar/rechazar ajustes Delivery desde WhatsApp
"""
Permite que el cliente autorice o rechace ajustes de peso/cantidad cuando la
variación supera la tolerancia de ±0.2 unidades.

El microservicio corre separado del ERP desktop, por eso este handler aplica la
respuesta directamente sobre la BD del ERP.

SDLC-WA-005: los servicios `core.*` que recalculaban y proyectaban el total se
eliminaron con el legacy de Delivery. Su regla, que es poca, vive aquí:
total = suma de `delivery_items.subtotal` redondeada a centavos, proyectada a
`ventas.total`. El rediseño de la aprobación es SDLC-WA-029.
"""
from __future__ import annotations
from whatsapp_service.domain.money import quantize_money, to_decimal

import logging
import sqlite3
from typing import Dict
from backend.shared.ids import new_uuid
from whatsapp_service.phone_number import possible_match_key
from whatsapp_service.infrastructure.security.redaction import redact_phone
from backend.shared.phone import same_phone

logger = logging.getLogger("wa.adjustment_approval")

# Mismo nombre que el `DeliveryEvents.TOTAL_UPDATED` del legacy eliminado.
DELIVERY_TOTAL_UPDATED = "DELIVERY_TOTAL_UPDATED"


def _clean_phone(phone: str) -> str:
    return possible_match_key(phone)


def _row_to_dict(row) -> Dict:
    return dict(row) if row else {}


class AdjustmentApprovalService:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.row_factory = sqlite3.Row

    def has_pending_for_phone(self, phone: str) -> bool:
        phone10 = _clean_phone(phone)
        if not phone10:
            return False
        rows = self.db.execute(
            """
            SELECT d.cliente_tel
            FROM delivery_items di
            JOIN delivery_orders d ON d.id = di.delivery_id
            WHERE di.adjustment_status='pending_customer'
              AND REPLACE(REPLACE(REPLACE(COALESCE(d.cliente_tel,''), '+',''), ' ', ''), '-', '') LIKE ?
            """,
            (f"%{phone10}",),
        ).fetchall()
        # SDLC-WA-012: el sufijo sólo acota; el teléfono debe ser el mismo E.164.
        return any(same_phone(phone, r[0]) for r in rows)

    def _columns(self, table: str) -> set:
        return {row[1] for row in self.db.execute(f"PRAGMA table_info({table})").fetchall()}

    def _recalculate_order_total(self, order_id: str):
        rows = self.db.execute(
            "SELECT COALESCE(subtotal, 0) FROM delivery_items WHERE delivery_id=?",
            (order_id,),
        ).fetchall()
        total = quantize_money(sum((to_decimal(r[0]) for r in rows), to_decimal(0)))
        if "weight_adjusted" in self._columns("delivery_orders"):
            self.db.execute(
                "UPDATE delivery_orders SET total=?, weight_adjusted=1 WHERE id=?",
                (total, order_id),
            )
        else:
            self.db.execute("UPDATE delivery_orders SET total=? WHERE id=?", (total, order_id))
        return total

    def _project_sale_total(self, venta_id, total) -> None:
        if venta_id and "total" in self._columns("ventas"):
            self.db.execute("UPDATE ventas SET total=? WHERE id=?", (total, str(venta_id)))

    def respond_latest_for_phone(self, phone: str, accepted: bool) -> Dict:
        try:
            return self._respond_latest_for_phone(phone, accepted)
        except Exception:
            # La conexión es compartida: nada a medio aplicar debe quedar para
            # el siguiente commit de otro flujo.
            self.db.rollback()
            raise

    def _respond_latest_for_phone(self, phone: str, accepted: bool) -> Dict:
        phone10 = _clean_phone(phone)
        if not phone10:
            return {"ok": False, "error": "telefono invalido"}

        row = self.db.execute(
            """
            SELECT di.*, d.id AS order_id, d.folio, d.venta_id, d.total AS order_total,
                   d.cliente_tel, d.cliente_nombre
            FROM delivery_items di
            JOIN delivery_orders d ON d.id = di.delivery_id
            WHERE di.adjustment_status='pending_customer'
              AND REPLACE(REPLACE(REPLACE(COALESCE(d.cliente_tel,''), '+',''), ' ', ''), '-', '') LIKE ?
            ORDER BY datetime(COALESCE(di.adjustment_requested_at, '1970-01-01')) DESC, di.id DESC
            """,
            (f"%{phone10}",),
        ).fetchall()
        # SDLC-WA-012: el sufijo sólo acota; el teléfono debe ser el mismo E.164.
        row = next((r for r in row if same_phone(phone, r["cliente_tel"])), None)
        if not row:
            return {"ok": False, "error": "no hay ajustes pendientes"}

        data = _row_to_dict(row)
        order_id = str(data["order_id"])  # REGLA CERO: identidad UUIDv7, sin int()
        item_id = str(data["id"])
        venta_id = data.get("venta_id")
        folio = data.get("folio") or f"DEL-{order_id}"

        if accepted:
            pending_qty = to_decimal(data.get("pending_prepared_qty") or data.get("cantidad") or 0)
            pending_subtotal = to_decimal(data.get("pending_subtotal") or (pending_qty * to_decimal(data.get("precio_unitario") or 0)))
            self.db.execute(
                """
                UPDATE delivery_items
                SET cantidad=?, prepared_qty=?, final_qty=?, subtotal=?,
                    adjustment_status='accepted', adjustment_response='accepted_by_customer',
                    adjustment_responded_at=datetime('now'), pending_prepared_qty=NULL,
                    pending_subtotal=NULL
                WHERE id=?
                """,
                (pending_qty, pending_qty, pending_qty, pending_subtotal, item_id),
            )
            action = "accepted"
        else:
            self.db.execute(
                """
                UPDATE delivery_items
                SET adjustment_status='rejected', adjustment_response='rejected_by_customer',
                    adjustment_responded_at=datetime('now'), pending_prepared_qty=NULL,
                    pending_subtotal=NULL, tolerance_exceeded=0
                WHERE id=?
                """,
                (item_id,),
            )
            action = "rejected"

        # Recalcular total del pedido desde delivery_items; ventas se actualiza solo vía proyección controlada.
        old_total = quantize_money(to_decimal(data.get("order_total") or 0))
        new_total = self._recalculate_order_total(order_id)
        self._project_sale_total(venta_id, new_total)
        pending_left = self.db.execute(
            "SELECT 1 FROM delivery_items WHERE delivery_id=? AND adjustment_status='pending_customer' LIMIT 1",
            (order_id,),
        ).fetchone()
        pending_flag = 1 if pending_left else 0

        self.db.execute(
            "UPDATE delivery_orders SET adjustment_pending=?, adjustment_blocked_state='' WHERE id=?",
            (pending_flag, order_id),
        )

        event_type = "DELIVERY_ADJUSTMENT_ACCEPTED" if accepted else "DELIVERY_ADJUSTMENT_REJECTED"
        # El evento es parte del cambio: si no se registra, no se aplica nada.
        # SDLC-WA-011 (decisión 2026-12-09): la bitácora lleva el teléfono
        # enmascarado (`***` + últimos 4), nunca el número completo.
        self.db.execute(
            """
            INSERT INTO wa_event_log(id, event_type, data_json, sucursal_id, prioridad, timestamp)
            SELECT ?, ?,
                   json_object('order_id', ?, 'old_total', ?, 'new_total', ?, 'folio', ?, 'cliente_tel', ?),
                   sucursal_id, 35, datetime('now')
            FROM delivery_orders WHERE id=?
            """,
            (new_uuid(), DELIVERY_TOTAL_UPDATED, order_id, old_total, new_total, folio,
             redact_phone(data["cliente_tel"]) if data.get("cliente_tel") else "",
             order_id),
        )
        self.db.execute(
            """
            INSERT INTO wa_event_log(id, event_type, data_json, sucursal_id, prioridad, timestamp)
            SELECT ?, ?,
                   json_object('order_id', ?, 'item_id', ?, 'folio', ?, 'response', ?, 'total', ?),
                   sucursal_id, 40, datetime('now')
            FROM delivery_orders WHERE id=?
            """,
            (new_uuid(), event_type, order_id, item_id, folio, action, new_total, order_id),
        )

        self.db.commit()
        return {
            "ok": True,
            "order_id": order_id,
            "item_id": item_id,
            "folio": folio,
            "accepted": bool(accepted),
            "total": new_total,
            "pending_left": bool(pending_flag),
        }
