"""Destino de un aviso de la campana (SDLC-ORD-008).

Un aviso guarda su referencia en `notification_inbox.datos`; aquí se traduce a
«qué ruta del shell, qué página y qué registro». Sólo se resuelven tipos
conocidos: un `order_id` en un aviso de CRM o de Productos no es un pedido de
Pedidos y no se adivina. Un tipo sin destino devuelve `None` y el aviso sólo se
marca leído, como antes.

Contrato genérico: otro módulo agrega su resolución en `_RESOLVERS` y su vista
implementa `open_record(page_id, record_id) -> bool`.
"""
from __future__ import annotations

from dataclasses import dataclass

from backend.domain.orders_delivery.policies.notification_policy import (
    DELIVERY_FAILED_ALERT_TYPE,
    NOTICE_FAILED_ALERT_TYPE,
)

ORDERS_DELIVERY_ROUTE_ID = "orders_delivery.workspace"


@dataclass(frozen=True)
class NotificationTarget:
    route_id: str
    page_id: str
    record_id: str


def _failed_delivery(data: dict) -> NotificationTarget | None:
    if data.get("delivery_job_id"):
        return NotificationTarget(ORDERS_DELIVERY_ROUTE_ID, "orders_failed_deliveries",
                                  str(data["delivery_job_id"]))
    return _order(data)


def _order(data: dict) -> NotificationTarget | None:
    if data.get("order_id"):
        return NotificationTarget(ORDERS_DELIVERY_ROUTE_ID, "orders_all", str(data["order_id"]))
    return None


_RESOLVERS = {
    DELIVERY_FAILED_ALERT_TYPE: _failed_delivery,
    NOTICE_FAILED_ALERT_TYPE: _order,
}


def resolve_notification_target(kind: str, data: dict | None) -> NotificationTarget | None:
    resolver = _RESOLVERS.get(kind or "")
    if resolver is None or not isinstance(data, dict):
        return None
    return resolver(data)
