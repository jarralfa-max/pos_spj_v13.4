"""Dispatch and delivery use cases (master prompt §36-40). These orchestrate
BOTH aggregates (`CustomerOrder` and `DeliveryJob`) in one transaction — the
aggregates themselves never reference each other (§5), only the use case
layer coordinates them.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from backend.application.orders_delivery.dto import CustomerOrderDTO, DeliveryJobDTO
from backend.application.orders_delivery.permissions import OrdersDeliveryPermissions
from backend.application.orders_delivery.result import OrderResult, fail_from_domain_error
from backend.application.orders_delivery.audit import OrdersDeliveryAuditActions
from backend.application.orders_delivery.use_cases._base import _OrdersDeliveryBaseUseCase
from backend.application.orders_delivery.use_cases.delivery_settings_use_cases import (
    delivery_notification_settings,
    delivery_pin_threshold,
)
from backend.domain.orders_delivery.delivery_job import DeliveryAttempt
from backend.domain.orders_delivery.events import DeliveryEvents
from backend.domain.orders_delivery.exceptions import (
    DeliveryJobNotFoundError,
    DriverNotOnRouteError,
    OrderNotFoundError,
    OrdersDeliveryDomainError,
)
from backend.domain.orders_delivery.policies.delivery_proof_policy import (
    PIN_LENGTH,
    DeliveryPinPolicy,
    DriverLocationPolicy,
)
from backend.domain.orders_delivery.policies.dispatch_policy import DispatchPolicy
from backend.domain.orders_delivery.policies.notification_policy import (
    DELIVERY_FAILED_ALERT_TYPE,
    DeliveryNotificationPolicy,
)
from backend.domain.orders_delivery.value_objects.delivery_evidence import DeliveryEvidence
from backend.infrastructure.db.repositories.orders_delivery.unit_of_work import (
    OrdersDeliveryUnitOfWork,
)
from backend.infrastructure.integrations.orders_delivery_inventory_client import (
    OrdersDeliveryInventoryClient,
)
from backend.infrastructure.integrations.orders_delivery_internal_notifier import (
    OrdersDeliveryInternalNotifier,
)
from backend.infrastructure.integrations.orders_delivery_notice_outbox import (
    OrdersDeliveryNoticeOutbox,
)
from backend.infrastructure.integrations.orders_delivery_whatsapp_client import (
    OrdersDeliveryWhatsAppClient,
)
from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.orders_delivery.dispatch")


def _queue_customer_notice(outbox: OrdersDeliveryNoticeOutbox, order, event_name: str,
                           operation_id: str, *, delivery_pin: str | None = None,
                           settings=None):
    """El aviso queda en `whatsapp_outbox` en la transacción del hecho
    (SDLC-ORD-006). Antes era una sola llamada: si fallaba, se perdía.
    `settings`: ajustes de avisos de la sucursal (SDLC-ORD-011)."""
    message = DeliveryNotificationPolicy.customer_message(
        event_name, settings, order_number=order.order_number or order.id)
    if message is None:
        return None
    if delivery_pin:
        message += (f" Tu código de entrega es {delivery_pin}. Dáselo al repartidor sólo "
                    "cuando recibas tu pedido.")
    return outbox.enqueue(
        route="send", phone=order.contact_phone or "", operation_id=operation_id,
        branch_id=order.branch_id, order_id=order.id,
        order_number=order.order_number or order.id, message=message)


class DispatchDeliveryJobUseCase(_OrdersDeliveryBaseUseCase):
    def __init__(self, authorization=None, *,
                 whatsapp_client: OrdersDeliveryWhatsAppClient | None = None) -> None:
        super().__init__(authorization)
        self._whatsapp = whatsapp_client or OrdersDeliveryWhatsAppClient()

    def execute(self, connection, *, delivery_job_id: str, actor_user_id: str,
                operation_id: str) -> OrderResult:
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.DISPATCH)
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)

        with OrdersDeliveryUnitOfWork(connection) as uow:
            job = uow.delivery_jobs.get(delivery_job_id)
            if job is None:
                return fail_from_domain_error(
                    DeliveryJobNotFoundError(f"Job de entrega {delivery_job_id} no existe"),
                    operation_id=operation_id)
            order = uow.orders.get(job.order_id)
            if order is None:
                return fail_from_domain_error(
                    OrderNotFoundError(f"Pedido {job.order_id} no existe"),
                    operation_id=operation_id)
            try:
                DispatchPolicy.ensure_can_dispatch(
                    fulfillment_status=order.fulfillment_status,
                    customer_approval_status=order.customer_approval_status,
                    has_assigned_driver=bool(job.assigned_driver_id))
                job.mark_ready_to_dispatch()
                job.dispatch()
                order.mark_dispatched()
                # La mercancía sale de la sucursal aquí (SDLC-ORD-004, decisión
                # del responsable: «al despachar»), en esta misma transacción:
                # sin descuento no hay despacho.
                OrdersDeliveryInventoryClient(connection, branch_id=order.branch_id).commit_order(
                    order, operation_id=operation_id, actor_user_id=actor_user_id)
            except OrdersDeliveryDomainError as exc:
                uow.rollback()
                return fail_from_domain_error(exc, operation_id=operation_id)
            # SDLC-ORD-007: PIN de 4 dígitos si el pedido supera el umbral de la
            # sucursal. Sólo se emite si hay a quién mandarlo: sin teléfono, o con
            # el aviso de despacho apagado en la sucursal (SDLC-ORD-011), el
            # cliente nunca lo recibiría y la entrega no podría cerrarse.
            ajustes = delivery_notification_settings(uow.settings, job.branch_id)
            pin = None
            if (order.contact_phone or "").strip() and ajustes.customer_enabled(
                    DeliveryEvents.DISPATCHED) and DeliveryPinPolicy.requires_pin(
                    order.totals.grand_total, delivery_pin_threshold(uow.settings, job.branch_id)):
                pin = f"{secrets.randbelow(10 ** PIN_LENGTH):0{PIN_LENGTH}d}"
                job.issue_delivery_pin(pin)
            uow.delivery_jobs.save(job)
            uow.orders.save(order)
            self._emit_delivery(
                uow, DeliveryEvents.DISPATCHED, entity_id=job.id, operation_id=operation_id,
                branch_id=job.branch_id, actor_user_id=actor_user_id, order_id=order.id)
            if pin is not None:
                self._audit(
                    uow, OrdersDeliveryAuditActions.DELIVERY_PIN_ISSUED, entity="DeliveryJob",
                    entity_id=job.id, branch_id=job.branch_id, actor_user_id=actor_user_id,
                    operation_id=operation_id, order_total=str(order.totals.grand_total))
            avisos = OrdersDeliveryNoticeOutbox(connection, whatsapp=self._whatsapp)
            aviso = _queue_customer_notice(avisos, order, DeliveryEvents.DISPATCHED,
                                           operation_id, delivery_pin=pin, settings=ajustes)

        notification_sent = avisos.deliver(aviso)
        return OrderResult.ok(
            "Pedido despachado", entity_id=job.id, operation_id=operation_id,
            delivery_job=DeliveryJobDTO.from_entity(job), order=CustomerOrderDTO.from_entity(order),
            notification_sent=notification_sent)


class MarkInTransitUseCase(_OrdersDeliveryBaseUseCase):
    def execute(self, connection, *, delivery_job_id: str, actor_user_id: str,
                operation_id: str) -> OrderResult:
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.DELIVERY_VIEW)
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)

        with OrdersDeliveryUnitOfWork(connection) as uow:
            job = uow.delivery_jobs.get(delivery_job_id)
            if job is None:
                return fail_from_domain_error(
                    DeliveryJobNotFoundError(f"Job de entrega {delivery_job_id} no existe"),
                    operation_id=operation_id)
            try:
                job.mark_in_transit()
            except OrdersDeliveryDomainError as exc:
                return fail_from_domain_error(exc, operation_id=operation_id)
            uow.delivery_jobs.save(job)
            self._emit_delivery(
                uow, DeliveryEvents.OUT_FOR_DELIVERY, entity_id=job.id, operation_id=operation_id,
                branch_id=job.branch_id, actor_user_id=actor_user_id)
        return OrderResult.ok(
            "Pedido en tránsito", entity_id=job.id, operation_id=operation_id,
            delivery_job=DeliveryJobDTO.from_entity(job))


class ConfirmArrivalUseCase(_OrdersDeliveryBaseUseCase):
    def execute(self, connection, *, delivery_job_id: str, actor_user_id: str,
                operation_id: str) -> OrderResult:
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.ARRIVAL_CONFIRM)
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)

        with OrdersDeliveryUnitOfWork(connection) as uow:
            job = uow.delivery_jobs.get(delivery_job_id)
            if job is None:
                return fail_from_domain_error(
                    DeliveryJobNotFoundError(f"Job de entrega {delivery_job_id} no existe"),
                    operation_id=operation_id)
            try:
                job.mark_arrived()
            except OrdersDeliveryDomainError as exc:
                return fail_from_domain_error(exc, operation_id=operation_id)
            uow.delivery_jobs.save(job)
            self._emit_delivery(
                uow, DeliveryEvents.ARRIVED, entity_id=job.id, operation_id=operation_id,
                branch_id=job.branch_id, actor_user_id=actor_user_id)
        return OrderResult.ok(
            "Llegada confirmada", entity_id=job.id, operation_id=operation_id,
            delivery_job=DeliveryJobDTO.from_entity(job))


class RecordDeliveryAttemptUseCase(_OrdersDeliveryBaseUseCase):
    """§38-40: records one delivery attempt (success or failure) and
    resolves both aggregates — `DeliveryJob.status` (via `record_attempt`)
    and, on success, `CustomerOrder.complete_delivery()`. A failed attempt
    does NOT complete the order — failed-delivery/redelivery handling is
    ORD-19's own use cases, working from `DeliveryJob.status == FAILED`.
    """

    def __init__(self, authorization=None, *,
                 whatsapp_client: OrdersDeliveryWhatsAppClient | None = None,
                 internal_notifier_factory=OrdersDeliveryInternalNotifier) -> None:
        super().__init__(authorization)
        self._whatsapp = whatsapp_client or OrdersDeliveryWhatsAppClient()
        self._internal_notifier_factory = internal_notifier_factory

    def execute(
        self, connection, *, delivery_job_id: str, successful: bool, actor_user_id: str,
        operation_id: str, recipient_name: str | None = None,
        signature_reference: str | None = None, photo_reference: str | None = None,
        pin_verified: bool = False, latitude: float | None = None,
        longitude: float | None = None, notes: str | None = None,
        failure_reason: str | None = None, delivery_pin: str | None = None,
    ) -> OrderResult:
        # `pin_verified` ya no se toma del llamador (SDLC-ORD-007): sólo el
        # servidor puede afirmarlo, comparando `delivery_pin` con el emitido.
        del pin_verified
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.DELIVERY_CONFIRM)
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)

        with OrdersDeliveryUnitOfWork(connection) as uow:
            job = uow.delivery_jobs.get(delivery_job_id)
            if job is None:
                return fail_from_domain_error(
                    DeliveryJobNotFoundError(f"Job de entrega {delivery_job_id} no existe"),
                    operation_id=operation_id)
            order = uow.orders.get(job.order_id)
            if order is None:
                return fail_from_domain_error(
                    OrderNotFoundError(f"Pedido {job.order_id} no existe"),
                    operation_id=operation_id)
            try:
                pin_verified = job.verify_delivery_pin(delivery_pin) if successful else False
            except OrdersDeliveryDomainError as exc:
                return fail_from_domain_error(exc, operation_id=operation_id)
            evidence = DeliveryEvidence(
                recipient_name=recipient_name, signature_reference=signature_reference,
                photo_reference=photo_reference, pin_verified=pin_verified,
                latitude=latitude, longitude=longitude, notes=notes,
            ) if successful else None
            try:
                attempt = DeliveryAttempt.create(
                    delivery_job_id=job.id, successful=successful, evidence=evidence,
                    failure_reason=failure_reason)
                job.start_delivery_attempt()
                job.record_attempt(attempt)
                if successful:
                    order.complete_delivery()
            except OrdersDeliveryDomainError as exc:
                return fail_from_domain_error(exc, operation_id=operation_id)
            uow.delivery_jobs.save(job)
            uow.orders.save(order)
            event_name = DeliveryEvents.COMPLETED if successful else DeliveryEvents.FAILED
            self._emit_delivery(
                uow, event_name, entity_id=job.id, operation_id=operation_id,
                branch_id=job.branch_id, actor_user_id=actor_user_id)
            avisos = OrdersDeliveryNoticeOutbox(connection, whatsapp=self._whatsapp)
            ajustes = delivery_notification_settings(uow.settings, job.branch_id)
            aviso = _queue_customer_notice(avisos, order, event_name, operation_id,
                                           settings=ajustes)
            if (not successful and DeliveryNotificationPolicy.requires_internal_alert(event_name)
                    and ajustes.alert_enabled(DELIVERY_FAILED_ALERT_TYPE)):
                # En la misma transacción que el intento (SDLC-ORD-006): la alerta
                # es una fila de la bandeja, no una llamada que pueda perderse.
                # Destinatarios: quien tenga DELIVERY.alertas.ver en la sucursal
                # (SDLC-ORD-011), ya no el texto de rol.
                self._internal_notifier_factory(connection).notify_permission_holders(
                    permission=OrdersDeliveryPermissions.ALERTS_VIEW, branch_id=job.branch_id,
                    tipo=DELIVERY_FAILED_ALERT_TYPE,
                    titulo=f"Entrega fallida — pedido {order.order_number or order.id}",
                    cuerpo=failure_reason or "Sin motivo especificado",
                    datos={"delivery_job_id": job.id, "order_id": order.id})
        notification_sent = avisos.deliver(aviso)
        return OrderResult.ok(
            "Intento de entrega registrado", entity_id=job.id, operation_id=operation_id,
            delivery_job=DeliveryJobDTO.from_entity(job),
            order=CustomerOrderDTO.from_entity(order), successful=successful,
            notification_sent=notification_sent)


class RecordDriverLocationUseCase(_OrdersDeliveryBaseUseCase):
    """SDLC-ORD-007: un punto de la posición del repartidor mientras está en ruta
    (decisión del responsable: «toda la ruta»).

    - Sólo el propio repartidor reporta su posición (`actor_user_id`), y sólo si
      tiene al menos un job en ruta (`DriverLocationPolicy.ROUTE_STATUSES`). Fuera
      de ruta no se guarda nada: es su privacidad.
    - Idempotente por `operation_id`: la cola offline de la PWA puede reenviarlo.
    - Retención: cada punto nuevo purga los recibidos hace más de
      `DriverLocationPolicy.RETENTION_DAYS` días.
    """

    def execute(self, connection, *, actor_user_id: str, operation_id: str,
                latitude: float, longitude: float, accuracy_meters: float | None = None,
                captured_at: str | None = None) -> OrderResult:
        try:
            self._auth.require(actor_user_id, OrdersDeliveryPermissions.DELIVERY_VIEW)
            DriverLocationPolicy.validate(latitude, longitude, accuracy_meters)
        except OrdersDeliveryDomainError as exc:
            return fail_from_domain_error(exc, operation_id=operation_id)

        ahora = datetime.now(timezone.utc)
        with OrdersDeliveryUnitOfWork(connection) as uow:
            if uow.driver_locations.exists_operation(operation_id):
                return OrderResult.ok("Ubicación ya registrada", operation_id=operation_id,
                                      duplicate=True)
            en_ruta = [job for job in uow.delivery_jobs.list_for_driver(actor_user_id)
                       if job.status in DriverLocationPolicy.ROUTE_STATUSES]
            if not en_ruta:
                return fail_from_domain_error(
                    DriverNotOnRouteError("El repartidor no tiene entregas en ruta"),
                    operation_id=operation_id)
            uow.driver_locations.add(
                location_id=new_uuid(), driver_id=actor_user_id, branch_id=en_ruta[0].branch_id,
                latitude=float(latitude), longitude=float(longitude),
                accuracy_meters=None if accuracy_meters is None else int(round(accuracy_meters)),
                captured_at=captured_at or ahora.isoformat(timespec="seconds"),
                received_at=ahora.isoformat(timespec="seconds"), operation_id=operation_id)
            limite = ahora - timedelta(days=DriverLocationPolicy.RETENTION_DAYS)
            uow.driver_locations.purge_received_before(limite.isoformat(timespec="seconds"))
        return OrderResult.ok("Ubicación registrada", operation_id=operation_id,
                              duplicate=False)
