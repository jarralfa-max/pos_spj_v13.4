"""Lectura de la configuración de Pedidos por sucursal (SDLC-ORD-007)."""

from __future__ import annotations

from decimal import Decimal

from backend.application.orders_delivery.use_cases.delivery_settings_use_cases import (
    delivery_notification_settings,
    delivery_pin_threshold,
)
from backend.domain.orders_delivery.policies.notification_policy import (
    BranchNotificationSettings,
)
from backend.infrastructure.db.repositories.orders_delivery.settings_repository import (
    OrdersDeliverySettingsRepository,
)


class DeliverySettingsQueryService:
    def __init__(self, connection) -> None:
        self._repo = OrdersDeliverySettingsRepository(connection)

    def pin_threshold(self, branch_id: str) -> Decimal:
        """Monto a partir del cual (estrictamente mayor) se exige el PIN de entrega."""
        return delivery_pin_threshold(self._repo, branch_id)

    def notification_settings(self, branch_id: str) -> BranchNotificationSettings:
        """Avisos de Pedidos de la sucursal (SDLC-ORD-011); de fábrica si no hay ajustes."""
        return delivery_notification_settings(self._repo, branch_id)
