"""Pasadas periódicas del escritorio que necesitan infraestructura (composición).

El shell no importa `backend.infrastructure` por cada pasada (guardia
`test_frontend_infrastructure_imports_ratchet`): las compone aquí.
"""

from __future__ import annotations


def drain_orders_delivery_notices(connection):
    """Reintenta los avisos al cliente de Pedidos (idempotente por mensaje)."""
    from backend.infrastructure.integrations.orders_delivery_notice_outbox import (
        OrdersDeliveryNoticeOutbox,
    )
    return OrdersDeliveryNoticeOutbox(connection).drain()


def run_station_replication_pass(connection):
    """Una pasada de replicación (sin vinculación al central no hace nada)."""
    from backend.infrastructure.sync.station_transport import run_station_replication
    return run_station_replication(connection)


__all__ = ["drain_orders_delivery_notices", "run_station_replication_pass"]
