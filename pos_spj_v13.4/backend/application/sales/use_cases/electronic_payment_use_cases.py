"""Cobro electrónico con proveedor sobre una venta (SDLC-PAY-008).

Antes `SaleStatus.PAYMENT_PENDING`, `Sale.mark_payment_pending()` y el evento
`SALE_PAYMENT_PENDING` existían y nadie los usaba: toda venta pasaba de cobro
a COMPLETED en el mismo clic, así que inventario, Caja, Finanzas y Fidelidad
podían reaccionar antes de saber si el pago electrónico se aprobó.

Ciclo (decisión del responsable 2026-11-02: «inventario en reserva, se libera
hasta confirmar el pago; puntos y caja no»):

1. `StartSaleElectronicPaymentUseCase`: la venta en cobro pasa a
   PAYMENT_PENDING, su mercancía queda RESERVADA y se crea la intención de
   pago (contexto Pagos, PAY-007) por la porción electrónica. No se registra
   ningún pago, no se completa, no hay evento `SALE_COMPLETED`: sin Caja, sin
   asiento y sin puntos.
2. `ResolveSaleElectronicPaymentUseCase`: consulta al proveedor (la única
   fuente que aprueba) y
   - APROBADO → la venta vuelve a cobro, se registra el pago MERCADO_PAGO con
     el id del proveedor como referencia y, si queda cubierta, se completa por
     la ruta única `CheckoutSaleUseCase` (que confirma la reserva). Sólo ahí
     hay Caja, Finanzas y puntos.
   - RECHAZADO / CANCELADO / EXPIRADO / EN REVISIÓN → la venta vuelve a cobro
     sin pagos nuevos ni efectos; la reserva sigue (la libera cancelar la
     venta o la consume el siguiente cobro).
   - En espera → nada cambia.
3. `CancelSaleElectronicPaymentUseCase`: cancela en el proveedor; si el
   proveedor ya lo aprobó, se aplica como aprobado (nunca se borra).

Mientras la venta está en PAYMENT_PENDING el dominio no admite otros pagos,
anulaciones, canje de puntos, completarla, cancelarla ni regresarla al
carrito: primero se resuelve el cobro electrónico.

Sin UI todavía (PAY-013) ni proveedor real (PAY-009): el proveedor llega por
`PaymentProviderPort`.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from backend.application.payments.use_cases import (
    CancelPaymentIntentUseCase,
    CreatePaymentIntentUseCase,
    RefreshPaymentIntentUseCase,
    payments_enabled_for_branch,
)
from backend.application.sales.dto import SaleDTO
from backend.application.sales.permissions import SalesPermissions
from backend.application.sales.result import SaleResult, fail_from_domain_error
from backend.application.sales.use_cases._base import _SalesBaseUseCase
from backend.application.sales.use_cases.checkout_use_cases import CheckoutSaleUseCase
from backend.application.sales.use_cases.payment_use_cases import RecordSalePaymentUseCase
from backend.domain.payments.enums import OPEN_INTENT_STATUSES, PaymentIntentStatus
from backend.domain.sales.enums import PaymentMethod, SaleStatus
from backend.domain.sales.events import SaleEvents
from backend.domain.sales.exceptions import InventoryShortageError, SalesDomainError
from backend.domain.sales.policies.payment_policy import SalePaymentPolicy, to_cents
from backend.domain.sales.value_objects.money import money
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.infrastructure.db.repositories.sales.unit_of_work import SalesUnitOfWork
from backend.shared.ids import derived_uuidv7

logger = logging.getLogger("spj.sales.electronic_payment")

_SALE = "SALE"


class _ElectronicBase(_SalesBaseUseCase):
    def __init__(self, provider, authorization=None, inventory_authorization=None,
                 customer_authorization=None, *, authorizer_authorization=None,
                 costs=None, feature_gate=None) -> None:
        super().__init__(authorization, inventory_authorization, customer_authorization,
                         authorizer_authorization=authorizer_authorization)
        self._provider = provider
        self._costs = costs
        self._gate = feature_gate or payments_enabled_for_branch

    def _back_to_checkout(self, connection, *, sale_id: str, actor_user_id: str,
                          operation_id: str, reason: str, release: bool = False) -> None:
        """PAYMENT_PENDING → CHECKOUT_PENDING, sin pagos ni efectos."""
        with SalesUnitOfWork(connection) as uow:
            sale, denied = self._load_sale(uow, sale_id, actor_user_id, operation_id)
            if denied is not None or sale.status is not SaleStatus.PAYMENT_PENDING:
                return
            sale.resume_checkout_after_electronic_payment()
            if release and sale.inventory_reservation_id:
                self._inventory_client(connection, branch_id=sale.branch_id,
                                       actor_user_id=actor_user_id).release(
                    sale.inventory_reservation_id, reason=reason)
                sale.inventory_reservation_id = None
            uow.sales.save(sale)

    def _apply_outcome(self, connection, intent, *, actor_user_id: str,
                       operation_id: str) -> SaleResult:
        """Lo que la venta hace con el estado ya consultado de la intención."""
        status = intent.status
        if status in OPEN_INTENT_STATUSES:
            return SaleResult.ok("Esperando la confirmación del pago", entity_id=intent.aggregate_id,
                                 operation_id=operation_id, intent_id=intent.id,
                                 intent_status=status.value, pending=True)
        if status is PaymentIntentStatus.APPROVED:
            return self._apply_approved(connection, intent, actor_user_id=actor_user_id,
                                        operation_id=operation_id)
        self._back_to_checkout(connection, sale_id=intent.aggregate_id,
                               actor_user_id=actor_user_id, operation_id=operation_id,
                               reason=status.value.lower())
        mensajes = {
            PaymentIntentStatus.REJECTED: "El pago electrónico fue rechazado",
            PaymentIntentStatus.CANCELLED: "El pago electrónico se canceló",
            PaymentIntentStatus.EXPIRED: "El pago electrónico expiró",
            PaymentIntentStatus.REVIEW_REQUIRED:
                "El pago electrónico requiere revisión; no se aplicó a la venta",
            PaymentIntentStatus.REFUNDED: "El pago electrónico fue reembolsado",
        }
        return SaleResult.fail(
            mensajes.get(status, "El pago electrónico no se aprobó")
            + ". La venta regresó al cobro sin pagos nuevos.",
            f"ELECTRONIC_PAYMENT_{status.value}", operation_id=operation_id,
            intent_id=intent.id, intent_status=status.value)

    def _apply_approved(self, connection, intent, *, actor_user_id: str,
                        operation_id: str) -> SaleResult:
        sale_id = intent.aggregate_id
        # 1. Volver a cobro (si no se hizo ya en un intento anterior).
        with SalesUnitOfWork(connection) as uow:
            sale, denied = self._load_sale(uow, sale_id, actor_user_id, operation_id)
            if denied is not None:
                return denied
            if sale.status is SaleStatus.COMPLETED:
                return SaleResult.ok("Venta finalizada", entity_id=sale.id,
                                     operation_id=operation_id, replayed=True,
                                     sale=SaleDTO.from_entity(sale), intent_id=intent.id)
            if sale.status is SaleStatus.PAYMENT_PENDING:
                sale.resume_checkout_after_electronic_payment()
                uow.sales.save(sale)
        # 2. El pago aprobado entra a la venta, con el id del proveedor como
        #    referencia. Clave derivada de la intención: reintentar no lo duplica.
        pago = RecordSalePaymentUseCase(self._auth, self._inventory_auth,
                                        self._customer_auth).execute(
            connection, sale_id=sale_id, method=PaymentMethod.MERCADO_PAGO.value,
            amount=intent.amount, actor_user_id=actor_user_id,
            operation_id=derived_uuidv7(intent.id, "sale-payment"),
            reference=intent.provider_payment_id)
        if not pago.success:
            logger.error("Pago aprobado %s no entró a la venta %s: %s", intent.id, sale_id,
                         pago.message)
            return SaleResult.fail(
                f"El pago electrónico está aprobado pero no se pudo aplicar: {pago.message}",
                "APPROVED_PAYMENT_NOT_APPLIED", operation_id=operation_id,
                intent_id=intent.id, intent_status=intent.status.value)
        with SalesUnitOfWork(connection) as uow:
            sale, denied = self._load_sale(uow, sale_id, actor_user_id, operation_id)
            if denied is not None:
                return denied
            outstanding = sale.totals.total - sale.total_paid
        if outstanding > 0:
            return SaleResult.ok(
                f"Pago electrónico aprobado; faltan {outstanding} por cobrar",
                entity_id=sale_id, operation_id=operation_id, intent_id=intent.id,
                intent_status=intent.status.value, sale=SaleDTO.from_entity(sale),
                outstanding=outstanding)
        # 3. Completar por la ruta única (inventario, folio, Caja, outbox).
        return CheckoutSaleUseCase(
            self._auth, self._inventory_auth, self._customer_auth,
            authorizer_authorization=self._authorizer_auth, costs=self._costs).execute(
            connection, sale_id=sale_id, actor_user_id=actor_user_id,
            operation_id=derived_uuidv7(intent.id, "sale-checkout"))


class StartSaleElectronicPaymentUseCase(_ElectronicBase):
    def execute(self, connection, *, sale_id: str, amount: Decimal, actor_user_id: str,
                operation_id: str, method: str = "POINT", channel: str = "POS") -> SaleResult:
        try:
            self._auth.require(actor_user_id, SalesPermissions.PAYMENT_MERCADO_PAGO)
        except SalesDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)

        prior = PaymentIntentRepository(connection).get_by_operation_id(operation_id)
        if prior is not None:
            if prior.aggregate_type != _SALE or prior.aggregate_id != sale_id:
                return SaleResult.fail("La operación ya inició otro cobro; use una clave nueva",
                                       "IDEMPOTENCY_CONFLICT", operation_id=operation_id)
            return SaleResult.ok("Cobro electrónico ya iniciado", entity_id=sale_id,
                                 operation_id=operation_id, replayed=True,
                                 intent_id=prior.id, intent_status=prior.status.value)

        reservada_aqui = False
        with SalesUnitOfWork(connection) as uow:
            sale, denied = self._load_sale(uow, sale_id, actor_user_id, operation_id)
            if denied is not None:
                return denied
            if not self._gate(connection, sale.branch_id, user_id=actor_user_id):
                return SaleResult.fail(
                    "El cobro electrónico con proveedor no está habilitado en esta sucursal",
                    "PAYMENTS_DISABLED", operation_id=operation_id)
            try:
                amount = money(amount, allow_zero=False)
                if amount != to_cents(amount):
                    return SaleResult.fail("El importe electrónico va en centavos",
                                           "INVALID_MONEY", operation_id=operation_id)
                SalePaymentPolicy.ensure_can_record_payment(sale.status)
                SalePaymentPolicy.ensure_amount_allowed(
                    method=PaymentMethod.MERCADO_PAGO, amount=amount,
                    outstanding=sale.totals.total - sale.total_paid)
                sale.mark_payment_pending()
            except SalesDomainError as exc:
                return fail_from_domain_error(exc, operation_id=operation_id)
            if sale.goods_lines and not sale.inventory_reservation_id:
                try:
                    sale.inventory_reservation_id = self._inventory_client(
                        connection, branch_id=sale.branch_id,
                        actor_user_id=actor_user_id).reserve_for_sale(sale)
                    reservada_aqui = True
                except InventoryShortageError:
                    # Sin existencia: el cobro final pide la autorización de
                    # siempre (venta sin existencia); esperar el pago no la salta.
                    logger.info("Venta %s espera pago sin reserva (faltante)", sale.id)
                except SalesDomainError as exc:
                    uow.rollback()
                    return fail_from_domain_error(exc, operation_id=operation_id)
            uow.sales.save(sale)
            self._emit(uow, SaleEvents.PAYMENT_PENDING, entity_id=sale.id,
                       operation_id=operation_id, branch_id=sale.branch_id,
                       actor_user_id=actor_user_id, method=PaymentMethod.MERCADO_PAGO.value,
                       amount=str(amount))

        intento = CreatePaymentIntentUseCase(self._provider, feature_gate=self._gate).execute(
            connection, operation_id=operation_id, aggregate_type=_SALE, aggregate_id=sale_id,
            branch_id=sale.branch_id, channel=channel, method=method, purpose="FULL"
            if amount == sale.totals.total else "BALANCE", amount=amount,
            actor_user_id=actor_user_id)
        if not intento.success:
            self._back_to_checkout(connection, sale_id=sale_id, actor_user_id=actor_user_id,
                                   operation_id=operation_id, reason="not_started",
                                   release=reservada_aqui)
            return SaleResult.fail(intento.message, intento.code or "PAYMENT_NOT_STARTED",
                                   operation_id=operation_id)
        return SaleResult.ok("Esperando la confirmación del pago", entity_id=sale_id,
                             operation_id=operation_id, intent_id=intento.intent.id,
                             intent_status=intento.intent.status.value)


class ResolveSaleElectronicPaymentUseCase(_ElectronicBase):
    """Consulta el último cobro electrónico de la venta y aplica el resultado.
    La llama la pantalla de espera (PAY-013), la conciliación (PAY-011) o el
    worker del webhook (PAY-010); repetirla no duplica nada."""

    def execute(self, connection, *, sale_id: str, actor_user_id: str,
                operation_id: str) -> SaleResult:
        try:
            self._auth.require(actor_user_id, SalesPermissions.PAYMENT_MERCADO_PAGO)
        except SalesDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)
        with SalesUnitOfWork(connection) as uow:
            _sale, denied = self._load_sale(uow, sale_id, actor_user_id, operation_id)
        if denied is not None:
            return denied
        intents = PaymentIntentRepository(connection).list_for(_SALE, sale_id)
        if not intents:
            return SaleResult.fail("La venta no tiene cobro electrónico", "NOT_FOUND",
                                   operation_id=operation_id)
        intent = intents[-1]
        # También las que se dieron por perdidas: así se descubre una
        # aprobación tardía (queda en revisión, no toca la venta).
        if intent.status not in {PaymentIntentStatus.REVIEW_REQUIRED,
                                 PaymentIntentStatus.REFUNDED}:
            refresh = RefreshPaymentIntentUseCase(self._provider).execute(
                connection, intent_id=intent.id)
            intent = refresh.intent or intent
        return self._apply_outcome(connection, intent, actor_user_id=actor_user_id,
                                   operation_id=operation_id)


class CancelSaleElectronicPaymentUseCase(_ElectronicBase):
    def execute(self, connection, *, sale_id: str, actor_user_id: str,
                operation_id: str) -> SaleResult:
        try:
            self._auth.require(actor_user_id, SalesPermissions.PAYMENT_MERCADO_PAGO)
        except SalesDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)
        with SalesUnitOfWork(connection) as uow:
            _sale, denied = self._load_sale(uow, sale_id, actor_user_id, operation_id)
        if denied is not None:
            return denied
        intent = PaymentIntentRepository(connection).find_open_for(_SALE, sale_id)
        if intent is None:
            return SaleResult.fail("La venta no tiene un cobro electrónico en curso",
                                   "NOT_FOUND", operation_id=operation_id)
        result = CancelPaymentIntentUseCase(self._provider).execute(
            connection, intent_id=intent.id)
        intent = result.intent or intent
        if not result.success and intent.status in OPEN_INTENT_STATUSES:
            return SaleResult.fail(result.message, result.code or "CANCEL_FAILED",
                                   operation_id=operation_id, intent_id=intent.id)
        return self._apply_outcome(connection, intent, actor_user_id=actor_user_id,
                                   operation_id=operation_id)
