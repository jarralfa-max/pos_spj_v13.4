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
