"""Conciliación por consulta de cobros sin resolver (SDLC-PAY-011).

Si la respuesta de creación se pierde, el POS se reinicia o el webhook nunca
llega, la intención queda CREATED/PENDING/UNKNOWN. Este caso de uso la
resuelve CONSULTANDO al proveedor con la misma referencia lógica
(``RefreshPaymentIntentUseCase``, la única vía que aprueba):

- nunca llama a ``create_order``: no crea un cobro nuevo, ni siquiera para
  una intención cuya creación se perdió (eso sólo lo hace el cajero al
  reintentar la MISMA operación, que reusa la clave de idempotencia);
- un resultado tardío se aplica una sola vez (la intención no retrocede de un
  estado final y el aviso lleva clave de deduplicación);
- al resolverse, deja un aviso en la campana del cajero que inició el cobro.

Se corre periódicamente desde la sesión (``payments.recovery``) y bajo demanda
para una intención (``intent_id``).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from backend.application.payments.use_cases import RefreshPaymentIntentUseCase
from backend.domain.payments.enums import OPEN_INTENT_STATUSES, PaymentIntentStatus
from backend.infrastructure.db.repositories.payments.unit_of_work import PaymentsUnitOfWork

logger = logging.getLogger("spj.payments.recovery")

#: No se consulta lo que se tocó hace menos de esto: el webhook o el propio
#: POS probablemente lo estén resolviendo.
DEFAULT_GRACE_SECONDS = 60

_TITLES = {
    PaymentIntentStatus.APPROVED: "Cobro electrónico aprobado",
    PaymentIntentStatus.REJECTED: "Cobro electrónico rechazado",
    PaymentIntentStatus.CANCELLED: "Cobro electrónico cancelado",
    PaymentIntentStatus.EXPIRED: "Cobro electrónico vencido",
    PaymentIntentStatus.REFUNDED: "Cobro electrónico reembolsado",
    PaymentIntentStatus.REVIEW_REQUIRED: "Cobro electrónico en revisión",
}


@dataclass(slots=True)
class RecoveryReport:
    checked: int = 0
    resolved: list[str] = field(default_factory=list)
    still_open: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


class InAppPaymentNotifier:
    """Aviso en la campana (tabla `notification_inbox`) para quien inició el cobro."""

    def __init__(self, connection) -> None:
        from backend.infrastructure.notifications.in_app_inbox_repository import (
            InAppInboxRepository,
        )
        self._conn = connection
        self._inbox = InAppInboxRepository(connection)

    def notify_resolved(self, intent) -> bool:
        if not intent.created_by:
            return False
        delivered = self._inbox.deliver(
            recipient_user_id=str(intent.created_by), kind="PAYMENT_LATE_RESULT",
            title=_TITLES.get(intent.status, "Cobro electrónico actualizado"),
            body=(f"El cobro de {intent.amount} {intent.currency} quedó "
                  f"{intent.status.value} al consultar al proveedor."),
            data={"payment_intent_id": intent.id, "aggregate_type": intent.aggregate_type,
                  "aggregate_id": intent.aggregate_id, "status": intent.status.value},
            branch_id=intent.branch_id,
            dedupe_key=f"payment-late:{intent.id}:{intent.status.value}",
            severity="warning" if intent.status is not PaymentIntentStatus.APPROVED else "info")
        self._conn.commit()
        return delivered


class RecoverPendingPaymentIntentsUseCase:
    def __init__(self, provider, *, notifier=None, expected_collector_id: str | None = None,
                 grace_seconds: int = DEFAULT_GRACE_SECONDS) -> None:
        self._provider = provider
        self._notifier = notifier
        self._collector = expected_collector_id
        self._grace = max(0, int(grace_seconds))

    def execute(self, connection, *, intent_id: str | None = None, limit: int = 50,
                now: datetime | None = None) -> RecoveryReport:
        report = RecoveryReport()
        with PaymentsUnitOfWork(connection) as uow:
            if intent_id is not None:
                one = uow.intents.get(intent_id)
                candidates = [one] if one is not None and one.is_open else []
            else:
                cutoff = ((now or datetime.now(timezone.utc)) - timedelta(seconds=self._grace)
                          ).isoformat(timespec="seconds")
                candidates = uow.intents.list_open(
                    provider=getattr(self._provider, "name", None), updated_before=cutoff,
                    limit=limit)
        refresh = RefreshPaymentIntentUseCase(self._provider,
                                              expected_collector_id=self._collector)
        notifier = self._notifier if self._notifier is not None else InAppPaymentNotifier(
            connection)
        for intent in candidates:
            report.checked += 1
            try:
                result = refresh.execute(connection, intent_id=intent.id)
            except Exception:  # noqa: BLE001 - una intención no detiene a las demás
                logger.exception("No se pudo recuperar el cobro %s", intent.id)
                report.failed.append(intent.id)
                continue
            current = result.intent or intent
            if not result.success and result.code == "PROVIDER_UNAVAILABLE":
                report.failed.append(intent.id)
                continue
            if current.status in OPEN_INTENT_STATUSES:
                report.still_open.append(intent.id)
                continue
            report.resolved.append(intent.id)
            try:
                notifier.notify_resolved(current)
            except Exception:  # noqa: BLE001 - el aviso no deshace la resolución
                logger.exception("No se pudo avisar la resolución del cobro %s", intent.id)
        if report.checked:
            logger.info("Recuperación de cobros: %d consultados, %d resueltos, %d abiertos, "
                        "%d con error", report.checked, len(report.resolved),
                        len(report.still_open), len(report.failed))
        return report


def mercado_pago_provider_factory(connection):
    """El proveedor real con la fuente única del token (SDLC-PAY-022). Para
    consultar no hace falta terminal."""
    from backend.infrastructure.payments.mercado_pago_orders_provider import (
        MercadoPagoOrdersProvider,
    )
    from backend.security.secrets.default_secret_store import build_default_secret_store

    return MercadoPagoOrdersProvider.from_integration(connection, build_default_secret_store())


def run_payment_recovery(connection, provider_factory) -> RecoveryReport | None:
    """Tick periódico de la sesión. Sin cobros abiertos no construye el
    proveedor; sin credencial configurada no hace nada (y lo registra)."""
    with PaymentsUnitOfWork(connection) as uow:
        if not uow.intents.list_open(limit=1):
            return None
    try:
        provider = provider_factory(connection)
    except Exception as exc:  # noqa: BLE001 - sin proveedor no hay consulta posible
        logger.warning("Recuperación de cobros sin proveedor configurado: %s", exc)
        return None
    if provider is None:
        return None
    return RecoverPendingPaymentIntentsUseCase(provider).execute(connection)
