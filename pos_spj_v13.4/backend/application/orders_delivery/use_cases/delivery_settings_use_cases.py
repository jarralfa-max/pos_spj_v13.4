"""Configuración de Pedidos por sucursal (SDLC-ORD-007).

Hoy un solo parámetro: el monto a partir del cual (estrictamente mayor) una
entrega exige el PIN de 4 dígitos. Decisión del responsable: «PIN 4 dígitos si
el monto es mayor a 500, valor configurable». Sin fila guardada vale el de
fábrica, `DEFAULT_PIN_THRESHOLD`.

Se edita desde Pedidos → Configuración (regla: Configuración no duplica módulos)
y exige `DELIVERY.configuracion.editar`, igual que las zonas.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from backend.application.orders_delivery.audit import OrdersDeliveryAuditActions
from backend.application.orders_delivery.permissions import OrdersDeliveryPermissions
from backend.application.orders_delivery.result import OrderResult, fail_from_domain_error
from backend.application.orders_delivery.use_cases._base import _OrdersDeliveryBaseUseCase
from backend.domain.orders_delivery.exceptions import (
    InvalidDeliverySettingError,
    OrdersDeliveryDomainError,
)
from backend.domain.orders_delivery.policies.delivery_proof_policy import DEFAULT_PIN_THRESHOLD
from backend.domain.orders_delivery.policies.notification_policy import (
    CONFIGURABLE_ALERT_TYPES,
    CONFIGURABLE_CUSTOMER_EVENTS,
    BranchNotificationSettings,
    alert_enabled_key,
    customer_enabled_key,
    customer_template_key,
    validate_template,
)
from backend.infrastructure.db.repositories.orders_delivery.settings_repository import (
    PIN_MIN_AMOUNT_KEY,
)
from backend.infrastructure.db.repositories.orders_delivery.unit_of_work import (
    OrdersDeliveryUnitOfWork,
)


def delivery_pin_threshold(settings_repository, branch_id: str) -> Decimal:
    """Umbral vigente de la sucursal; el de fábrica si no hay fila o es ilegible."""
    guardado = settings_repository.get(branch_id, PIN_MIN_AMOUNT_KEY)
    if guardado is None:
        return DEFAULT_PIN_THRESHOLD
    try:
        return Decimal(guardado)
    except InvalidOperation:
        return DEFAULT_PIN_THRESHOLD


def delivery_notification_settings(settings_repository, branch_id: str
                                   ) -> BranchNotificationSettings:
    """Ajustes de avisos de la sucursal (SDLC-ORD-011); de fábrica si no hay filas."""
    return BranchNotificationSettings.from_values(
        lambda key: settings_repository.get(branch_id, key))


def _monto(valor) -> Decimal:
    texto = str(valor if valor is not None else "").strip().replace(",", "")
    try:
        monto = Decimal(texto)
    except InvalidOperation as exc:
        raise InvalidDeliverySettingError(f"El monto no es un número válido: {valor!r}") from exc
    if not monto.is_finite() or monto < 0:
        raise InvalidDeliverySettingError("El monto debe ser un número mayor o igual a cero")
    return monto.quantize(Decimal("0.01"))


class SetDeliveryPinThresholdUseCase(_OrdersDeliveryBaseUseCase):
    def execute(self, connection, *, branch_id: str, amount, actor_user_id: str,
                operation_id: str) -> OrderResult:
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.SETTINGS_MANAGE)
            monto = _monto(amount)
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)
        with OrdersDeliveryUnitOfWork(connection) as uow:
            anterior = delivery_pin_threshold(uow.settings, branch_id)
            uow.settings.set(branch_id, PIN_MIN_AMOUNT_KEY, str(monto), updated_by=actor_user_id)
            self._audit(
                uow, OrdersDeliveryAuditActions.DELIVERY_PIN_THRESHOLD_UPDATED,
                entity="OrdersDeliverySettings", entity_id=branch_id, branch_id=branch_id,
                actor_user_id=actor_user_id, operation_id=operation_id,
                previous=str(anterior), amount=str(monto))
        return OrderResult.ok(
            f"PIN de entrega exigido en pedidos mayores a ${monto:,.2f}",
            entity_id=branch_id, operation_id=operation_id, amount=str(monto))


class UpdateDeliveryNotificationSettingsUseCase(_OrdersDeliveryBaseUseCase):
    """SDLC-ORD-011: avisos de Pedidos por sucursal (decisión del responsable
    2026-11-21). Enciende/apaga cada aviso al cliente y cambia su texto, y
    enciende/apaga cada alerta interna. Exige `DELIVERY.notificacion.gestionar`.

    `customer_notices = {evento: {"enabled": bool, "template": str}}`; una
    plantilla vacía vuelve al texto de fábrica. `internal_alerts = {tipo: bool}`.
    Sólo se tocan las claves que vienen; todo se valida antes de escribir nada.
    """

    def execute(self, connection, *, branch_id: str, customer_notices: dict,
                internal_alerts: dict, actor_user_id: str, operation_id: str) -> OrderResult:
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.NOTIFICATIONS_MANAGE)
            cambios = self._cambios(customer_notices or {}, internal_alerts or {})
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)
        with OrdersDeliveryUnitOfWork(connection) as uow:
            for key, value in cambios.items():
                uow.settings.set(branch_id, key, value, updated_by=actor_user_id)
            self._audit(
                uow, OrdersDeliveryAuditActions.DELIVERY_NOTIFICATION_SETTINGS_UPDATED,
                entity="OrdersDeliverySettings", entity_id=branch_id, branch_id=branch_id,
                actor_user_id=actor_user_id, operation_id=operation_id, changes=cambios)
        return OrderResult.ok("Avisos de la sucursal guardados", entity_id=branch_id,
                              operation_id=operation_id)

    @staticmethod
    def _cambios(customer_notices: dict, internal_alerts: dict) -> dict[str, str]:
        cambios: dict[str, str] = {}
        for event, ajuste in customer_notices.items():
            if event not in CONFIGURABLE_CUSTOMER_EVENTS:
                raise InvalidDeliverySettingError(f"Aviso al cliente desconocido: {event!r}")
            ajuste = ajuste or {}
            if "enabled" in ajuste:
                cambios[customer_enabled_key(event)] = "1" if ajuste["enabled"] else "0"
            if "template" in ajuste:
                cambios[customer_template_key(event)] = validate_template(ajuste["template"])
        for alert_type, encendida in internal_alerts.items():
            if alert_type not in CONFIGURABLE_ALERT_TYPES:
                raise InvalidDeliverySettingError(f"Alerta interna desconocida: {alert_type!r}")
            cambios[alert_enabled_key(alert_type)] = "1" if encendida else "0"
        return cambios
