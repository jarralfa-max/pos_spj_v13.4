"""Casos de uso del contexto Pagos (SDLC-PAY-007).

El proveedor (Mercado Pago en PAY-009; `FakePaymentProvider` en pruebas) se
inyecta por `PaymentProviderPort`. Pagos no es dueño de la venta, el
inventario, la caja ni las cuentas: sólo de la intención de cobro. Ventas
aplica el pago aprobado por sus propios casos de uso (PAY-008).

Reglas:
- La intención se GUARDA antes de llamar al proveedor: si la respuesta se
  pierde, la intención existe con su `idempotency_key` y un reintento reusa
  la misma clave, así que el proveedor no crea una segunda orden.
- El mismo `operation_id` (el clic, SDLC-ARQ-IDEM-001) devuelve la misma
  intención; con otros datos es un CONFLICTO, no un éxito.
- Timeout → DESCONOCIDO, que se resuelve por consulta (`Refresh…`).
- El cobro con proveedor se enciende por sucursal con el flag
  `pagos.mercado_pago` (migración 460) y se verifica aquí, en el backend.
- Permisos `MODULO.accion` de cobrar/cancelar/reembolsar: SDLC-PAY-023.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from backend.domain.payments.entities import PaymentIntent
from backend.domain.payments.enums import (
    OPEN_INTENT_STATUSES,
    PaymentIntentStatus,
)
from backend.domain.payments.exceptions import (
    PaymentConfirmationMismatchError,
    PaymentDomainError,
)
from backend.domain.payments.ports import (
    PaymentProviderError,
    PaymentProviderUnavailableError,
)
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentAlreadyOpenError,
)
from backend.infrastructure.db.repositories.payments.unit_of_work import PaymentsUnitOfWork
from backend.shared.ids import derived_uuidv7

logger = logging.getLogger("spj.payments")

PAYMENTS_FEATURE_FLAG = "pagos.mercado_pago"


@dataclass(frozen=True, slots=True)
class PaymentResult:
    success: bool
    message: str = ""
    code: str | None = None
    intent: PaymentIntent | None = None
    replayed: bool = False
    changed: bool = False

    @classmethod
    def ok(cls, message: str, **kw) -> "PaymentResult":
        return cls(True, message, **kw)

    @classmethod
    def fail(cls, message: str, code: str, **kw) -> "PaymentResult":
        return cls(False, message, code, **kw)


def payments_enabled_for_branch(connection: Any, branch_id: str | None, *,
                                user_id: str | None = None) -> bool:
    """El flag `pagos.mercado_pago` resuelto para la sucursal. Sin flag, sin
    esquema de flags o sin sucursal: APAGADO (falla cerrado)."""
    if not branch_id:
        return False
    try:
        from backend.domain.feature_flags.policies.feature_flag_evaluation_policy import (
            resolve_flag_value,
        )
        from backend.infrastructure.db.repositories.feature_flags.feature_flag_repository import (
            SqliteFeatureFlagRepository,
        )
        from backend.infrastructure.db.repositories.feature_flags.feature_flag_rule_repository import (  # noqa: E501
            SqliteFeatureFlagRuleRepository,
        )
        flag = SqliteFeatureFlagRepository(connection).get_by_code(PAYMENTS_FEATURE_FLAG)
        if flag is None:
            return False
        rules = SqliteFeatureFlagRuleRepository(connection).list_for_flag(flag.id)
        return bool(resolve_flag_value(flag, rules, branch_id=branch_id, user_id=user_id,
                                       evaluation_key=branch_id))
    except Exception:  # noqa: BLE001 - sin flags legibles no se cobra con proveedor
        logger.warning("No se pudo leer el flag %s; cobro con proveedor apagado",
                       PAYMENTS_FEATURE_FLAG, exc_info=True)
        return False


class CreatePaymentIntentUseCase:
    def __init__(self, provider, *, feature_gate=None) -> None:
        self._provider = provider
        self._gate = feature_gate or payments_enabled_for_branch

    def execute(self, connection, *, operation_id: str, aggregate_type: str,
                aggregate_id: str, branch_id: str | None, channel: str, method: str,
                purpose: str, amount: Decimal, actor_user_id: str,
                currency: str = "MXN", expires_at: str | None = None) -> PaymentResult:
        if not str(operation_id or "").strip():
            return PaymentResult.fail("Falta la clave de la operación", "VALIDATION")
        with PaymentsUnitOfWork(connection) as uow:
            prior = uow.intents.get_by_operation_id(operation_id)
        if prior is not None:
            return self._replay(connection, prior, aggregate_type=aggregate_type,
                                aggregate_id=aggregate_id, amount=amount, currency=currency,
                                method=method)

        if not self._gate(connection, branch_id, user_id=actor_user_id):
            return PaymentResult.fail(
                "El cobro electrónico con proveedor no está habilitado en esta sucursal",
                "PAYMENTS_DISABLED")
        try:
            intent = PaymentIntent.create(
                aggregate_type=aggregate_type, aggregate_id=aggregate_id, channel=channel,
                method=method, purpose=purpose, amount=amount, currency=currency,
                expires_at=expires_at, operation_id=operation_id, branch_id=branch_id,
                created_by=actor_user_id, provider=getattr(self._provider, "name", None))
        except (ValueError, TypeError) as exc:
            return PaymentResult.fail(str(exc), "VALIDATION")

        try:
            with PaymentsUnitOfWork(connection) as uow:
                if uow.intents.find_open_for(intent.aggregate_type, intent.aggregate_id):
                    raise PaymentIntentAlreadyOpenError(
                        "La venta ya tiene un cobro electrónico en curso")
                uow.intents.add(intent)
        except PaymentIntentAlreadyOpenError as exc:
            return PaymentResult.fail(str(exc), "INTENT_ALREADY_OPEN")
        return self._submit(connection, intent)

    def _replay(self, connection, prior: PaymentIntent, *, aggregate_type, aggregate_id,
                amount, currency, method) -> PaymentResult:
        same = (prior.aggregate_type == str(aggregate_type or "").strip().upper()
                and prior.aggregate_id == str(aggregate_id or "").strip()
                and prior.method.value == str(getattr(method, "value", method))
                and prior.currency == str(currency or "").strip().upper()
                and _same_amount(prior.amount, amount))
        if not same:
            return PaymentResult.fail("La operación ya creó otro cobro; use una clave nueva",
                                      "IDEMPOTENCY_CONFLICT", intent=prior)
        if prior.status in {PaymentIntentStatus.CREATED, PaymentIntentStatus.UNKNOWN} \
                and not prior.provider_order_id:
            # La respuesta del proveedor se perdió: se reintenta con la MISMA clave.
            result = self._submit(connection, prior)
            return PaymentResult(result.success, result.message, result.code,
                                 intent=result.intent, replayed=True)
        return PaymentResult.ok("Cobro ya iniciado", intent=prior, replayed=True)

    def _submit(self, connection, intent: PaymentIntent) -> PaymentResult:
        try:
            order = self._provider.create_order(intent, idempotency_key=intent.idempotency_key)
        except PaymentProviderUnavailableError as exc:
            intent.mark_unknown(status_detail="create_timeout")
            _save(connection, intent)
            logger.warning("Cobro %s sin respuesta del proveedor: %s", intent.id, exc)
            return PaymentResult.ok(
                "El proveedor no respondió; el cobro se verificará por consulta",
                intent=intent, code="PROVIDER_UNKNOWN")
        except PaymentProviderError as exc:
            intent.reject()
            intent.status_detail = "create_failed"
            _save(connection, intent)
            return PaymentResult.fail(f"El proveedor rechazó el cobro: {exc}",
                                      "PROVIDER_REJECTED", intent=intent)
        intent.mark_pending(provider_order_id=order.provider_order_id,
                            checkout_url=order.checkout_url)
        _save(connection, intent)
        return PaymentResult.ok("Cobro enviado al proveedor", intent=intent)


class RefreshPaymentIntentUseCase:
    """Consulta AUTORITATIVA al proveedor y aplica lo que diga, traducido por
    la ACL. Es lo único que mueve una intención a aprobada."""

    def __init__(self, provider, *, expected_collector_id: str | None = None) -> None:
        self._provider = provider
        self._collector = expected_collector_id

    def execute(self, connection, *, intent_id: str) -> PaymentResult:
        with PaymentsUnitOfWork(connection) as uow:
            intent = uow.intents.get(intent_id)
        if intent is None:
            return PaymentResult.fail("Cobro electrónico inexistente", "NOT_FOUND")
        try:
            snapshot = self._provider.get_order(provider_order_id=intent.provider_order_id,
                                                external_reference=intent.external_reference)
        except PaymentProviderError as exc:
            return PaymentResult.fail(f"No se pudo consultar al proveedor: {exc}",
                                      "PROVIDER_UNAVAILABLE", intent=intent)
        if snapshot is None:
            return PaymentResult.ok("El proveedor aún no tiene la orden", intent=intent)
        if self._collector and snapshot.collector_id \
                and str(snapshot.collector_id) != str(self._collector):
            return self._review(connection, intent, "collector_mismatch",
                                "El cobro pertenece a otra cuenta del proveedor")
        if not intent.provider_order_id and snapshot.provider_order_id:
            intent.provider_order_id = snapshot.provider_order_id
        try:
            changed = intent.apply_provider_snapshot(snapshot)
        except PaymentConfirmationMismatchError as exc:
            return self._review(connection, intent, "provider_mismatch", str(exc))
        except PaymentDomainError as exc:
            return PaymentResult.fail(str(exc), "INVALID_TRANSITION", intent=intent)
        _save(connection, intent)
        if not changed and snapshot.status is not intent.status:
            logger.info("Cobro %s: estado tardío %s ignorado (queda %s)", intent.id,
                        snapshot.external_status, intent.status.value)
        return PaymentResult.ok("Cobro actualizado", intent=intent, changed=changed)

    @staticmethod
    def _review(connection, intent: PaymentIntent, detail: str, message: str) -> PaymentResult:
        if intent.status in OPEN_INTENT_STATUSES or intent.status is PaymentIntentStatus.APPROVED:
            intent.status = PaymentIntentStatus.REVIEW_REQUIRED
            intent.status_detail = detail
            _save(connection, intent)
        logger.warning("Cobro %s en revisión: %s", intent.id, message)
        return PaymentResult.fail(message, "PROVIDER_MISMATCH", intent=intent)


class CancelPaymentIntentUseCase:
    """Cancela en el proveedor y luego aplica lo que el proveedor diga: un
    pago que ya se aprobó nunca se borra por cancelar."""

    def __init__(self, provider) -> None:
        self._provider = provider

    def execute(self, connection, *, intent_id: str) -> PaymentResult:
        with PaymentsUnitOfWork(connection) as uow:
            intent = uow.intents.get(intent_id)
        if intent is None:
            return PaymentResult.fail("Cobro electrónico inexistente", "NOT_FOUND")
        if intent.status is PaymentIntentStatus.CANCELLED:
            return PaymentResult.ok("Cobro ya cancelado", intent=intent, replayed=True)
        if not intent.is_open:
            return PaymentResult.fail(f"El cobro ya está {intent.status.value}",
                                      "ALREADY_FINAL", intent=intent)
        snapshot = None
        try:
            if not intent.provider_order_id:
                # Sin respuesta de la creación: ¿el proveedor sí creó la orden?
                found = self._provider.get_order(
                    provider_order_id=None, external_reference=intent.external_reference)
                if found is not None and found.provider_order_id:
                    intent.provider_order_id = found.provider_order_id
            if intent.provider_order_id:
                snapshot = self._provider.cancel_order(
                    provider_order_id=intent.provider_order_id,
                    idempotency_key=derived_uuidv7(intent.idempotency_key, "cancel"))
        except PaymentProviderError as exc:
            return PaymentResult.fail(f"No se pudo cancelar en el proveedor: {exc}",
                                      "PROVIDER_UNAVAILABLE", intent=intent)
        if snapshot is not None:
            try:
                intent.apply_provider_snapshot(snapshot)
            except PaymentConfirmationMismatchError as exc:
                return RefreshPaymentIntentUseCase._review(
                    connection, intent, "provider_mismatch", str(exc))
        if intent.status is PaymentIntentStatus.APPROVED:
            _save(connection, intent)
            return PaymentResult.fail("El proveedor ya aprobó este cobro; no se cancela",
                                      "ALREADY_APPROVED", intent=intent)
        if intent.is_open:
            if snapshot is not None and snapshot.status in OPEN_INTENT_STATUSES \
                    and intent.provider_order_id:
                return PaymentResult.fail(
                    "El proveedor todavía no confirma la cancelación; vuelve a consultar",
                    "CANCEL_PENDING", intent=intent)
            intent.cancel()
        _save(connection, intent)
        return PaymentResult.ok("Cobro cancelado", intent=intent, changed=True)


def _save(connection, intent: PaymentIntent) -> None:
    with PaymentsUnitOfWork(connection) as uow:
        uow.intents.save(intent)


def _same_amount(stored: Decimal, requested) -> bool:
    try:
        return Decimal(str(requested)) == stored
    except Exception:  # noqa: BLE001
        return False
