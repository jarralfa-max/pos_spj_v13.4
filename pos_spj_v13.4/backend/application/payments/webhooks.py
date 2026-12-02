"""Webhook central de pagos e inbox durable (SDLC-PAY-010, ADR-MP-002).

`PaymentWebhookReceiver` es lo único que hace el router: verifica la firma
(`x-signature` con ventana de `ts`, `data.id` del query, cabeceras sin
distinción de mayúsculas), valida cuenta y ambiente, parsea estricto y GUARDA
la notificación antes de responder 200. Un reenvío con el mismo id de
notificación no se guarda dos veces.

`ProcessProviderNotificationsUseCase` es el worker: por cada notificación
pendiente busca la intención y dispara una CONSULTA autorizada al proveedor
(`RefreshPaymentIntentUseCase`), que compara monto, moneda, referencia y
cuenta antes de cambiar nada. El cuerpo del webhook nunca autoriza: es sólo
una señal para consultar. Proveedor caído → reintento con backoff; al agotar
los intentos → DEAD (dead-letter) para revisión.

Las notificaciones `payment` de un pago que no conocemos se ignoran (las
órdenes de Point/QR avisan con `order`); la conciliación por consulta
(PAY-011) cubre lo que no llegue.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from backend.application.payments.use_cases import RefreshPaymentIntentUseCase
from backend.domain.integrations.enums import WebhookSignatureScheme
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.infrastructure.db.repositories.payments.provider_event_repository import (
    ProviderEventRepository,
)
from backend.infrastructure.integrations.webhook_signature_verifier import (
    WebhookSignatureVerifier,
)

logger = logging.getLogger("spj.payments.webhooks")

PROVIDER_MERCADO_PAGO = "MERCADO_PAGO"
MAX_BODY_BYTES = 64 * 1024
SUPPORTED_TOPICS = frozenset({"order", "payment"})
_ID_MAX = 128


class WebhookRejected(Exception):
    def __init__(self, http_status: int, message: str) -> None:
        super().__init__(message)
        self.http_status = http_status


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _clean_id(value) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text or len(text) > _ID_MAX or any(ch.isspace() for ch in text):
        return None
    return text


class PaymentWebhookReceiver:
    def __init__(self, connection: Any, *, secret: str, expected_user_id: str | None = None,
                 expected_live_mode: bool | None = None, verifier=None,
                 provider: str = PROVIDER_MERCADO_PAGO) -> None:
        self._conn = connection
        self._secret = secret or ""
        self._user_id = str(expected_user_id) if expected_user_id else None
        self._live_mode = expected_live_mode
        self._verifier = verifier or WebhookSignatureVerifier()
        self._provider = provider

    def _connection(self):
        conn = self._conn
        return conn() if callable(conn) and not hasattr(conn, "execute") else conn

    def receive(self, *, headers: Mapping[str, str], query: Mapping[str, str],
                body: bytes) -> dict:
        if len(body) > MAX_BODY_BYTES:
            raise WebhookRejected(413, "Notificación demasiado grande")
        if not self._secret:
            # Falla cerrado: sin secreto no hay forma de verificar.
            raise WebhookRejected(503, "Webhook de pagos sin secreto configurado")
        if not self._verifier.verify(scheme=WebhookSignatureScheme.MERCADOPAGO_TS_V1,
                                     headers=dict(headers), body=body, secret=self._secret,
                                     query=dict(query)):
            raise WebhookRejected(401, "Firma inválida")
        try:
            datos = json.loads(body)
        except ValueError:
            raise WebhookRejected(400, "JSON inválido") from None
        if not isinstance(datos, dict) or not isinstance(datos.get("data"), dict):
            raise WebhookRejected(400, "Notificación sin 'data'")
        notification_id = _clean_id(datos.get("id"))
        resource_id = _clean_id(datos["data"].get("id"))
        topic = str(datos.get("type") or query.get("type") or "").strip().lower()
        if not notification_id or not resource_id or not topic:
            raise WebhookRejected(400, "Faltan id, type o data.id")
        if resource_id.lower() != str(query.get("data.id") or "").strip().lower():
            raise WebhookRejected(400, "data.id del cuerpo no coincide con el firmado")
        if self._live_mode is not None and datos.get("live_mode") is not self._live_mode:
            raise WebhookRejected(400, "Ambiente de la notificación incorrecto")
        if self._user_id is not None and str(datos.get("user_id") or "") != self._user_id:
            raise WebhookRejected(400, "La notificación es de otra cuenta")

        estado = "RECEIVED" if topic in SUPPORTED_TOPICS else "IGNORED"
        lower = {str(k).lower(): str(v) for k, v in dict(headers).items()}
        conn = self._connection()
        repo = ProviderEventRepository(conn)
        nuevo, event_id = repo.add(
            provider=self._provider, notification_id=notification_id,
            request_id=_clean_id(lower.get("x-request-id")), topic=topic,
            action=str(datos.get("action") or "")[:64] or None, resource_id=resource_id,
            payload_json=json.dumps(datos, sort_keys=True, ensure_ascii=False),
            received_at=_now(), status=estado,
            last_error=None if estado == "RECEIVED" else "unsupported_topic")
        conn.commit()   # durable ANTES de responder 200
        return {"received": True, "duplicate": not nuevo, "event_id": event_id}


class ProcessProviderNotificationsUseCase:
    def __init__(self, provider, *, expected_collector_id: str | None = None,
                 max_attempts: int = 8, base_delay_seconds: int = 30,
                 max_delay_seconds: int = 3600,
                 after_change: Callable[[Any, Any], None] | None = None) -> None:
        self._provider = provider
        self._refresh = RefreshPaymentIntentUseCase(
            provider, expected_collector_id=expected_collector_id)
        self._max = max(1, int(max_attempts))
        self._base = base_delay_seconds
        self._cap = max_delay_seconds
        self._after_change = after_change

    def execute(self, connection, *, limit: int = 50) -> dict:
        repo = ProviderEventRepository(connection)
        intents = PaymentIntentRepository(connection)
        report = {"processed": 0, "ignored": 0, "retried": 0, "dead": 0}
        ahora = _now()
        for evento in repo.due(now=ahora, limit=limit):
            if evento["topic"] == "order":
                intent = intents.find_by_provider_reference(
                    provider_order_id=evento["resource_id"])
            else:
                intent = intents.find_by_provider_reference(
                    provider_payment_id=evento["resource_id"])
            if intent is None:
                repo.finish(evento["id"], status="IGNORED", now=ahora, last_error="no_intent")
                connection.commit()
                report["ignored"] += 1
                continue
            result = self._refresh.execute(connection, intent_id=intent.id)
            if result.code == "PROVIDER_UNAVAILABLE":
                intentos = int(evento["attempts"]) + 1
                if intentos >= self._max:
                    repo.dead(evento["id"], attempts=intentos, now=ahora,
                              last_error=result.message[:200])
                    report["dead"] += 1
                    logger.error("Notificación %s a dead-letter: %s", evento["id"],
                                 result.message)
                else:
                    espera = min(self._cap, self._base * 2 ** (intentos - 1))
                    siguiente = (datetime.now(timezone.utc) + timedelta(seconds=espera)
                                 ).strftime("%Y-%m-%dT%H:%M:%S")
                    repo.retry_later(evento["id"], attempts=intentos,
                                     next_attempt_at=siguiente, last_error=result.message[:200])
                    report["retried"] += 1
                connection.commit()
                continue
            repo.finish(evento["id"], status="PROCESSED", now=ahora,
                        last_error=None if result.success else (result.code or "")[:64])
            connection.commit()
            report["processed"] += 1
            if result.changed and self._after_change is not None:
                self._after_change(connection, result.intent)
        return report


def inbox_metrics(connection) -> dict[str, int]:
    """Cuántas notificaciones hay por estado (para el tablero y alertas)."""
    return ProviderEventRepository(connection).counts()
