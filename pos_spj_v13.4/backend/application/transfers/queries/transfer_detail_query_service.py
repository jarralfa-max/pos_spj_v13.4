"""Detalle de una transferencia para las acciones del ciclo (integración
Logística 32cfbf): renglones con nombre del producto y cantidades por etapa, y
lo que falta por recibir de cada embarque. Sólo lectura."""

from __future__ import annotations

from decimal import Decimal

from backend.infrastructure.db.repositories.transfers.transfer_shipment_repository import (
    TransferReceiptRepository,
    TransferShipmentRepository,
)
from backend.infrastructure.db.repositories.transfers.transfer_write_repository import (
    TransferWriteRepository,
)


class TransferDetailQueryService:
    def __init__(self, connection) -> None:
        self._conn = connection

    def _names(self, ids) -> dict[str, str]:
        ids = sorted(set(ids))
        if not ids:
            return {}
        filas = self._conn.execute(
            f"SELECT id, name FROM products WHERE id IN ({','.join('?' for _ in ids)})",
            tuple(ids)).fetchall()
        return {str(r[0]): str(r[1] or "") for r in filas}

    def _profile(self, product_id: str) -> dict:
        """SDLC-TRF-001: qué exige el perfil del producto al recibir."""
        from backend.infrastructure.integrations.transfer_product_profiles import (
            SqliteProductTransferRules,
        )
        reglas = SqliteProductTransferRules(self._conn)
        calidad = reglas.get_transfer_rules(product_id)
        return {"catch_weight": reglas.is_catch_weight(product_id),
                "lot_required": calidad.lot_required,
                "expiration_required": reglas.requires_expiration_tracking(product_id),
                "temperature_required": calidad.temperature_required}

    def _dispatched_lots(self, line_id: str) -> list[dict]:
        """Lotes con que salió el renglón del origen (para elegir al recibir)."""
        try:
            filas = self._conn.execute(
                "SELECT DISTINCT l.lot_id, COALESCE(lt.lot_code, ''), COALESCE(lt.expiration_date, '')"
                " FROM inventory_ledger m JOIN inventory_ledger_lines l ON l.movement_id = m.id"
                " LEFT JOIN inventory_lots lt ON lt.id = l.lot_id"
                " WHERE m.source_document_id = ? AND m.movement_type = 'TRANSFER_DISPATCH'"
                " AND COALESCE(l.lot_id, '') <> '' ORDER BY l.rowid", (line_id,)).fetchall()
        except Exception:  # base sin inventario canónico
            return []
        return [{"lot_id": str(r[0]), "lot_code": str(r[1]), "expires_on": str(r[2])}
                for r in filas]

    def _destination_warehouses(self, transfer) -> dict:
        """SDLC-TRF-003: almacenes activos de la sucursal destino y el que propone la
        política (producción si la sucursal despieza)."""
        from backend.infrastructure.integrations.transfers_inventory_gateway import (
            default_receipt_warehouse,
        )
        branch = transfer.destination_node.branch_id
        fijo = transfer.destination_node.warehouse_id
        try:
            opciones = [(str(r[0]), str(r[1])) for r in self._conn.execute(
                "SELECT id, code || ' · ' || name FROM warehouses"
                " WHERE branch_id=? AND status='ACTIVE' ORDER BY name", (branch,))]
        except Exception:  # base sin almacenes
            opciones = []
        try:
            omision = fijo or default_receipt_warehouse(self._conn, branch)
        except Exception:  # varios sin marcar: se pide elegir
            omision = None
        return {"destination_warehouses": opciones,
                "default_destination_warehouse_id": omision,
                "destination_warehouse_fixed": bool(fijo)}

    def detail(self, transfer_id: str) -> dict | None:
        transfer = TransferWriteRepository(self._conn).get(transfer_id)
        if transfer is None:
            return None
        nombres = self._names(line.product_id for line in transfer.lines)
        lineas = [{
            "line_id": line.id, "product_id": line.product_id,
            "product_name": nombres.get(line.product_id, ""),
            "requested": line.requested_quantity, "approved": line.approved_quantity,
            "reserved": line.reserved_quantity, "picked": line.picked_quantity,
            "dispatched": line.dispatched_quantity, "received": line.received_quantity,
            "lot_required": line.lot_required,
            "catch_weight": self._profile(line.product_id)["catch_weight"],
            "dispatched_weight": line.dispatched_weight,
        } for line in transfer.lines]
        embarques = []
        envios, recibos = TransferShipmentRepository(self._conn), TransferReceiptRepository(self._conn)
        for shipment_id in envios.for_transfer(transfer.id):
            envio = envios.get(shipment_id)
            recibido = recibos.received_totals(shipment_id)
            pendientes = []
            for linea in envio.lines:
                resto = linea.quantity - recibido.get(linea.transfer_line_id,
                                                      (Decimal("0"), Decimal("0")))[0]
                if resto > 0:
                    base = next(l for l in lineas if l["line_id"] == linea.transfer_line_id)
                    perfil = self._profile(base["product_id"])
                    pendientes.append({"line_id": linea.transfer_line_id,
                                       "product_name": base["product_name"], "pending": resto,
                                       "lots": self._dispatched_lots(linea.transfer_line_id),
                                       **perfil})
            embarques.append({"shipment_id": shipment_id, "number": envio.shipment_number,
                              "dispatched_by": envio.dispatched_by_user_id,
                              "pending_lines": pendientes})
        destino = self._destination_warehouses(transfer)
        return {**destino, "transfer_id": transfer.id, "number": transfer.transfer_number,
                "status": transfer.status.value, "cold_chain": transfer.cold_chain_required,
                "requested_by": transfer.requested_by_user_id, "lines": lineas,
                "shipments": embarques}
