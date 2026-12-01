"""DriverLocationRepository — puntos de ubicación del repartidor en ruta
(`delivery_driver_locations`, SDLC-ORD-007). Nunca hace commit: la UoW lo hace.
"""

from __future__ import annotations

from backend.infrastructure.db.repositories.orders_delivery.base import (
    OrdersDeliveryRepositoryBase,
)


class DriverLocationRepository(OrdersDeliveryRepositoryBase):
    def exists_operation(self, operation_id: str) -> bool:
        return self._query_one(
            "SELECT 1 AS hay FROM delivery_driver_locations WHERE operation_id=?",
            (operation_id,)) is not None

    def add(self, *, location_id: str, driver_id: str, branch_id: str, latitude: float,
            longitude: float, accuracy_meters: int | None, captured_at: str,
            received_at: str, operation_id: str) -> None:
        self._execute(
            "INSERT OR IGNORE INTO delivery_driver_locations (id, driver_id, branch_id,"
            " latitude, longitude, accuracy_meters, captured_at, received_at, operation_id)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (location_id, driver_id, branch_id, latitude, longitude, accuracy_meters,
             captured_at, received_at, operation_id))

    def purge_received_before(self, cutoff_iso: str) -> None:
        self._execute("DELETE FROM delivery_driver_locations WHERE received_at < ?",
                      (cutoff_iso,))
