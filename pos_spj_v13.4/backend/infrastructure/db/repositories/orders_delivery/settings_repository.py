"""OrdersDeliverySettingsRepository — configuración de Pedidos por sucursal
(`orders_delivery_settings`, SDLC-ORD-007). Clave/valor en texto; quien lee
convierte. Nunca hace commit: la UoW lo hace.
"""

from __future__ import annotations

from backend.infrastructure.db.repositories.orders_delivery.base import (
    OrdersDeliveryRepositoryBase,
    now_iso,
)
from backend.shared.ids import new_uuid

#: Monto (decimal en texto) a partir del cual se exige el PIN de entrega.
PIN_MIN_AMOUNT_KEY = "delivery_pin_min_amount"


class OrdersDeliverySettingsRepository(OrdersDeliveryRepositoryBase):
    def get(self, branch_id: str, key: str) -> str | None:
        if not self._has_table():
            return None
        row = self._query_one(
            "SELECT setting_value FROM orders_delivery_settings"
            " WHERE branch_id=? AND setting_key=?", (branch_id, key))
        return None if row is None else row["setting_value"]

    def set(self, branch_id: str, key: str, value: str, *, updated_by: str | None) -> None:
        self._execute(
            "INSERT INTO orders_delivery_settings (id, branch_id, setting_key, setting_value,"
            " updated_by, updated_at) VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(branch_id, setting_key) DO UPDATE SET"
            " setting_value=excluded.setting_value, updated_by=excluded.updated_by,"
            " updated_at=excluded.updated_at",
            (new_uuid(), branch_id, key, value, updated_by, now_iso()))

    def _has_table(self) -> bool:
        return self._query_one(
            "SELECT 1 AS hay FROM sqlite_master WHERE type='table'"
            " AND name='orders_delivery_settings'") is not None
