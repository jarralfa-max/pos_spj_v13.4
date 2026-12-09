"""Bloqueo entre órdenes de trabajo y transferencias de un activo (SDLC-ASSET-015/016).

Decisión del responsable (2026-12-09): el bloqueo aplica sólo cuando el activo ya
salió, en los dos sentidos.

* No se INICIA (ni se reanuda) una OT mientras el activo tenga una transferencia
  EN TRÁNSITO (enviada y no recibida): el activo no está físicamente ahí.
  Solicitada, aprobada o preparada todavía no salió: la OT sí se puede iniciar.
* No se ENVÍA una transferencia mientras el activo tenga una OT que lo retiene en
  mantenimiento (en proceso, en pausa o esperando refacciones/proveedor). El envío
  queda bloqueado hasta que la OT se complete o se cancele.

Puro: recibe lo que ya leyó el caso de uso y sólo decide; el mensaje nombra la OT
o la transferencia que bloquea (nunca un UUID).
"""

from __future__ import annotations

from collections.abc import Iterable

from backend.domain.assets.entities.asset_transfer import AssetTransfer
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import AssetTransferStatus, MaintenanceWorkOrderStatus
from backend.domain.assets.exceptions import (
    AssetTransferNotAllowedError,
    MaintenanceStateInvalidError,
)

_WORK_ORDER_STATUS_LABELS = {
    MaintenanceWorkOrderStatus.IN_PROGRESS: "en proceso",
    MaintenanceWorkOrderStatus.PAUSED: "en pausa",
    MaintenanceWorkOrderStatus.WAITING_PARTS: "esperando refacciones",
    MaintenanceWorkOrderStatus.WAITING_PROVIDER: "esperando proveedor",
}


def _day(timestamp: str | None) -> str:
    return (timestamp or "")[:10]


def ensure_work_order_can_start(work_order: MaintenanceWorkOrder, asset_number: str,
                                open_transfer: AssetTransfer | None) -> None:
    """Rechaza iniciar o reanudar la OT si el activo está en tránsito."""
    if open_transfer is None or open_transfer.status is not AssetTransferStatus.IN_TRANSIT:
        return
    shipped = _day(open_transfer.shipped_at)
    sent = f" enviada el {shipped}" if shipped else " enviada"
    raise MaintenanceStateInvalidError(
        f"No se puede iniciar la orden {work_order.work_order_number}: el activo "
        f"{asset_number} está en tránsito por la transferencia{sent} y todavía no se "
        "recibe. Recíbela o recházala primero.")


def ensure_transfer_can_ship(transfer: AssetTransfer, asset_number: str,
                             open_work_orders: Iterable[MaintenanceWorkOrder]) -> None:
    """Rechaza enviar la transferencia si una OT retiene al activo en mantenimiento."""
    holders = sorted((wo for wo in open_work_orders
                      if wo.asset_id == transfer.asset_id and wo.holds_asset_in_maintenance),
                     key=lambda wo: wo.work_order_number)
    if not holders:
        return
    names = ", ".join(
        f"{wo.work_order_number} ({_WORK_ORDER_STATUS_LABELS.get(wo.status, wo.status.value)})"
        for wo in holders)
    if len(holders) == 1:
        noun, action = "la orden de trabajo", "Complétala o cancélala"
    else:
        noun, action = "las órdenes de trabajo", "Complétalas o cancélalas"
    raise AssetTransferNotAllowedError(
        f"No se puede enviar la transferencia del activo {asset_number}: tiene {noun} "
        f"{names}. {action} primero.")
