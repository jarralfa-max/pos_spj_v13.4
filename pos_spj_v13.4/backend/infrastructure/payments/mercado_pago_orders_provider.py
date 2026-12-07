"""Adaptador de Mercado Pago Orders API para `PaymentProviderPort` (SDLC-PAY-009).

Decisión del responsable (2026-11-02): SDK oficial ``mercadopago`` (el que
empaqueta el instalador), no ``httpx`` directo. El SDK acepta un cliente HTTP
inyectable: las pruebas le pasan un servidor falso y nunca salen a la red.

Validado contra la documentación vigente (mercadopago.com.mx/developers,
consultada el 2026-12-07; Point vía Orders API):

- ``POST /v1/orders`` con ``type="point"``, ``external_reference`` (≤ 64,
  letras, dígitos, ``-``/``_``: el UUIDv7 de la intención), ``transactions.
  payments[].amount`` como texto con 2 decimales, ``config.point.terminal_id``
  y la cabecera ``X-Idempotency-Key`` OBLIGATORIA. La clave es la
  ``idempotency_key`` de la intención: un reintento manda LA MISMA y Mercado
  Pago devuelve la misma orden (24 h).
- ``GET /v1/orders/{id}``; ``POST /v1/orders/{id}/cancel`` con
  ``X-Idempotency-Key`` y ``x-allow-cancelable-status: at_terminal`` (200 =
  cancelada; 202 = solicitada, el resultado llega después).
- Estados de la orden: created, at_terminal, processed, failed, expired,
  canceled, refunded, action_required (`mercado_pago_status_acl`).

Mapeo de errores (desconocido ≠ rechazado):

- red caída, timeout, respuesta ilegible o HTTP 5xx → ``PaymentProviderUnavailableError``
  (la intención queda DESCONOCIDA y se resuelve por consulta);
- HTTP 4xx → ``PaymentProviderError`` (definitivo: token, terminal ajena,
  terminal ocupada, clave de idempotencia reutilizada con otros datos).

No cubre (fuera de alcance): QR y Checkout (la referencia de QR no se pudo
verificar: 404), reembolsos (SDLC-PAY-020), vinculación de terminales
(SDLC-PAY-012). Sandbox: sólo prueba manual documentada en el runbook
(SDLC-PAY-029); ninguna prueba automatizada usa credenciales reales.
"""
from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping

from backend.domain.payments.enums import PaymentMethod
from backend.domain.payments.ports import (
    PaymentProviderError,
    PaymentProviderUnavailableError,
    ProviderOrder,
    ProviderPaymentSnapshot,
)
from backend.infrastructure.payments.mercado_pago_status_acl import translate_status

logger = logging.getLogger("spj.payments.mercado_pago")

_TIMEOUT_SECONDS = 15.0


def _amount_text(value: Decimal) -> str:
    return str(Decimal(value).quantize(Decimal("0.01")))


def _decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


class MercadoPagoOrdersProvider:
    name = "MERCADO_PAGO"

    def __init__(self, *, access_token: str, terminal_id: str | None = None,
                 webhook_secret: str | None = None, http_client: Any = None,
                 sdk_factory: Callable[..., Any] | None = None,
                 timeout_seconds: float = _TIMEOUT_SECONDS) -> None:
        if not str(access_token or "").strip():
            raise PaymentProviderError("Falta el Access Token de Mercado Pago")
        self._token = str(access_token).strip()
        self._terminal_id = (str(terminal_id).strip() or None) if terminal_id else None
        self._webhook_secret = webhook_secret
        self._http_client = http_client
        self._sdk_factory = sdk_factory
        self._timeout = float(timeout_seconds)

    def __repr__(self) -> str:  # el token nunca se imprime
        return f"MercadoPagoOrdersProvider(terminal_id={self._terminal_id!r})"

    @classmethod
    def from_integration(cls, connection, secret_store, *, environment: str = "PRODUCTION",
                         terminal_id: str | None = None, **kw) -> "MercadoPagoOrdersProvider":
        """Construye con la fuente única del token (SDLC-PAY-022)."""
        from backend.infrastructure.integrations.mercadopago_credential_resolver import (
            resolve_mercadopago_credential,
        )
        credential = resolve_mercadopago_credential(connection, secret_store,
                                                    environment=environment)
        return cls(access_token=credential.access_token, terminal_id=terminal_id, **kw)

    # ── SDK ────────────────────────────────────────────────────────────────
    def _sdk(self):
        if self._sdk_factory is not None:
            return self._sdk_factory(self._token, self._http_client)
        import mercadopago

        return mercadopago.SDK(self._token, http_client=self._http_client)

    def _options(self, idempotency_key: str | None = None, extra: dict | None = None):
        from mercadopago.config import RequestOptions

        headers = dict(extra or {})
        if idempotency_key:
            # El SDK pone una clave ALEATORIA por omisión; ésta la reemplaza
            # (misma clave en minúsculas) para que un reintento sea el mismo.
            headers["x-idempotency-key"] = str(idempotency_key)
        return RequestOptions(access_token=self._token, connection_timeout=self._timeout,
                              custom_headers=headers or None, max_retries=0)

    def _call(self, operation: str, fn) -> dict:
        try:
            answer = fn()
        except Exception as exc:  # noqa: BLE001 - red/timeout: resultado DESCONOCIDO
            logger.warning("Mercado Pago %s sin respuesta: %s", operation, type(exc).__name__)
            raise PaymentProviderUnavailableError(
                f"Mercado Pago no respondió ({type(exc).__name__})") from exc
        if not isinstance(answer, dict) or not isinstance(answer.get("status"), int):
            raise PaymentProviderUnavailableError("Respuesta ilegible de Mercado Pago")
        return answer

    @staticmethod
    def _error_code(answer: dict) -> str:
        body = answer.get("response")
        if isinstance(body, dict):
            errors = body.get("errors")
            if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                return str(errors[0].get("code") or "")[:64]
            return str(body.get("code") or body.get("error") or "")[:64]
        return ""

    def _raise_for(self, operation: str, answer: dict) -> None:
        status = answer["status"]
        code = self._error_code(answer)
        if status >= 500:
            raise PaymentProviderUnavailableError(
                f"Mercado Pago {operation}: HTTP {status} {code}".strip())
        raise PaymentProviderError(f"Mercado Pago {operation}: HTTP {status} {code}".strip())

    # ── puerto ─────────────────────────────────────────────────────────────
    def create_order(self, intent, *, idempotency_key: str) -> ProviderOrder:
        if PaymentMethod(intent.method) is not PaymentMethod.POINT:
            raise PaymentProviderError(
                f"El adaptador de Orders sólo cobra con Point; {intent.method.value} no "
                "está soportado")
        if not self._terminal_id:
            raise PaymentProviderError("La estación no tiene una terminal Point vinculada")
        if not str(idempotency_key or "").strip():
            raise PaymentProviderError("Falta la clave de idempotencia")
        payload = {
            "type": "point",
            "external_reference": intent.external_reference,
            "description": f"Venta {intent.external_reference[-8:]}",
            "transactions": {"payments": [{"amount": _amount_text(intent.amount)}]},
            "config": {"point": {"terminal_id": self._terminal_id,
                                 "print_on_terminal": "no_ticket"}},
        }
        answer = self._call("crear orden", lambda: self._sdk().order().create(
            payload, self._options(idempotency_key)))
        if answer["status"] not in (200, 201):
            self._raise_for("crear orden", answer)
        body = answer.get("response") or {}
        order_id = str(body.get("id") or "").strip() if isinstance(body, dict) else ""
        if not order_id:
            # Se creó (2xx) pero no sabemos qué: se resuelve consultando.
            raise PaymentProviderUnavailableError("Mercado Pago no devolvió el id de la orden")
        return ProviderOrder(provider_order_id=order_id)

    def get_order(self, *, provider_order_id: str | None,
                  external_reference: str) -> ProviderPaymentSnapshot | None:
        if not provider_order_id:
            # La búsqueda por referencia externa no está en la referencia
            # verificada: sin id no se adivina. Lo resuelve el reintento con
            # la MISMA clave de idempotencia o una persona (SDLC-PAY-011).
            return None
        answer = self._call("consultar orden", lambda: self._sdk().order().get(
            str(provider_order_id), self._options()))
        if answer["status"] == 404:
            return None
        if answer["status"] != 200:
            self._raise_for("consultar orden", answer)
        return self._snapshot(answer.get("response"))

    def cancel_order(self, *, provider_order_id: str,
                     idempotency_key: str) -> ProviderPaymentSnapshot:
        answer = self._call("cancelar orden", lambda: self._sdk().order().cancel(
            str(provider_order_id),
            self._options(idempotency_key, {"x-allow-cancelable-status": "at_terminal"})))
        status = answer["status"]
        if status in (200, 201):
            return self._snapshot(answer.get("response"))
        if status == 202 or status == 409:
            # 202: cancelación solicitada en la terminal; 409: ya cancelada o
            # ya no cancelable (p. ej. procesada). Manda lo que diga la orden.
            snapshot = self.get_order(provider_order_id=provider_order_id,
                                      external_reference="")
            if snapshot is None:
                raise PaymentProviderUnavailableError("La orden no se encontró tras cancelar")
            return snapshot
        self._raise_for("cancelar orden", answer)
        raise AssertionError("unreachable")  # pragma: no cover

    def refund(self, *, provider_payment_id: str, amount: Decimal,
               idempotency_key: str) -> ProviderPaymentSnapshot:
        raise PaymentProviderError("El reembolso con Mercado Pago es SDLC-PAY-020")

    def verify_notification(self, *, headers: Mapping[str, str],
                            query: Mapping[str, str], body: bytes) -> bool:
        if not self._webhook_secret:
            return False
        from backend.domain.integrations.enums import WebhookSignatureScheme
        from backend.infrastructure.integrations.webhook_signature_verifier import (
            WebhookSignatureVerifier,
        )
        return WebhookSignatureVerifier().verify(
            scheme=WebhookSignatureScheme.MERCADOPAGO_TS_V1, headers=dict(headers),
            body=body, secret=self._webhook_secret, query=dict(query))

    # ── capa anticorrupción ────────────────────────────────────────────────
    @staticmethod
    def _snapshot(body) -> ProviderPaymentSnapshot:
        if not isinstance(body, dict) or not body.get("id"):
            raise PaymentProviderUnavailableError("Orden ilegible de Mercado Pago")
        payments = ((body.get("transactions") or {}).get("payments") or [])
        payment = payments[0] if payments and isinstance(payments[0], dict) else {}
        amount = _decimal(payment.get("amount"))
        if len(payments) > 1:
            amount = sum((_decimal(p.get("amount")) or Decimal("0") for p in payments
                          if isinstance(p, dict)), Decimal("0"))
        status = body.get("status")
        detail = body.get("status_detail")
        return ProviderPaymentSnapshot(
            provider_order_id=str(body["id"]),
            status=translate_status(status, detail),
            external_status=str(status) if status is not None else None,
            provider_payment_id=str(payment["id"]) if payment.get("id") else None,
            amount=amount,
            currency=str(body.get("currency") or "").upper() or None,
            external_reference=body.get("external_reference"),
            status_detail=str(detail) if detail is not None else None,
            collector_id=str(body["user_id"]) if body.get("user_id") is not None else None,
        )
