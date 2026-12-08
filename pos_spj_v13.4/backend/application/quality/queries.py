"""Lo que Calidad tiene por inspeccionar en una sucursal.

Lectura de presentación: el producto por su nombre, el lote por su código y lo
retenido por Inventario en cuarentena. No decide nada; decidir es
`DecideOutputInspectionUseCase`.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class PendingInspection:
    inspection_id: str
    product_name: str
    lot_code: str
    held_quantity: Decimal
    requested_at: str
    source_module: str


class PendingInspectionsQueryService:
    def __init__(self, connection) -> None:
        self._conn = connection

    def list_pending(self, branch_id: str, *, limit: int = 200) -> list[PendingInspection]:
        filas = self._conn.execute(
            "SELECT i.id, p.name, l.lot_code, i.lot_id, i.product_id,"
            " i.requested_at, i.source_module"
            " FROM quality_inspections i"
            " LEFT JOIN products p ON p.id = i.product_id"
            " LEFT JOIN inventory_lots l ON l.id = i.lot_id"
            " WHERE i.branch_id = ? AND i.status = 'PENDING'"
            " ORDER BY i.requested_at, i.id LIMIT ?", (branch_id, max(1, int(limit)))).fetchall()
        return [PendingInspection(
            inspection_id=str(f[0]), product_name=str(f[1] or ""), lot_code=str(f[2] or ""),
            held_quantity=self._held_in_quarantine(f[3], f[4]), requested_at=str(f[5] or ""),
            source_module=str(f[6] or "")) for f in filas]

    def _held_in_quarantine(self, lot_id, product_id) -> Decimal:
        """Suma en Decimal (SDLC-CORE-006): sumar con un CAST a REAL desviaba
        cantidades como 0.1 + 0.2."""
        filas = self._conn.execute(
            "SELECT quantity FROM inventory_balances"
            " WHERE lot_id = ? AND product_id = ? AND inventory_status = 'QUARANTINED'",
            (lot_id, product_id)).fetchall()
        return sum((Decimal(str(f[0] or 0)) for f in filas), Decimal("0"))
