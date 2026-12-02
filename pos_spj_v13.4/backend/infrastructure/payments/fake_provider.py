"""Proveedor de pagos FALSO, en memoria (SDLC-PAY-007).

Sólo para pruebas y desarrollo: nunca habla con la red. Imita lo que importa
del proveedor real para probar el ciclo de la intención:

- deduplica `create_order` por `idempotency_key` (como `X-Idempotency-Key`);
- puede "perder" la respuesta de una creación (`fail_next_create`): la orden
  SÍ se crea pero quien llama recibe `PaymentProviderUnavailableError`;
- devuelve estados externos traducidos por la misma ACL que el adaptador real.
"""
from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal
from typing import Mapping

from backend.domain.payments.ports import (
    PaymentProviderError,
    PaymentProviderUnavailableError,
    ProviderOrder,
    ProviderPaymentSnapshot,
)
from backend.infrastructure.payments.mercado_pago_status_acl import translate_status


class FakePaymentProvider:
    name = "FAKE"

    def __init__(self, *, fail_next_create: bool = False, collector_id: str = "COLLECTOR-1",
                 webhook_secret: str = "fake-secret") -> None:
        self.fail_next_create = fail_next_create
        self.collector_id = collector_id
        self.webhook_secret = webhook_secret
        self.orders: dict[str, dict] = {}
        self.create_calls: list[dict] = []
        self.created: list[dict] = []
        self.get_calls: int = 0
        self._by_key: dict[str, str] = {}

    # ── puerto ───────────────────────────────────────────────────────────
    def create_order(self, intent, *, idempotency_key: str) -> ProviderOrder:
        self.create_calls.append({"idempotency_key": idempotency_key, "intent_id": intent.id})
        order_id = self._by_key.get(idempotency_key)
        if order_id is None:
            order_id = f"FAKE-ORD-{len(self.orders) + 1}"
            self._by_key[idempotency_key] = order_id
            self.orders[order_id] = {
                "status": "created", "status_detail": None, "payment_id": None,
                "amount": intent.amount, "currency": intent.currency,
                "external_reference": intent.external_reference,
                "collector_id": self.collector_id,
            }
            self.created.append({"provider_order_id": order_id,
                                 "idempotency_key": idempotency_key})
        if self.fail_next_create:
            self.fail_next_create = False
            raise PaymentProviderUnavailableError("timeout (simulado)")
        return ProviderOrder(provider_order_id=order_id)

    def get_order(self, *, provider_order_id: str | None,
                  external_reference: str) -> ProviderPaymentSnapshot | None:
        self.get_calls += 1
        if provider_order_id is None:
            provider_order_id = next(
                (oid for oid, o in self.orders.items()
                 if o["external_reference"] == external_reference), None)
        order = self.orders.get(provider_order_id or "")
        return None if order is None else self._snapshot(provider_order_id, order)

    def cancel_order(self, *, provider_order_id: str,
                     idempotency_key: str) -> ProviderPaymentSnapshot:
        order = self.orders.get(provider_order_id)
        if order is None:
            raise PaymentProviderError("orden inexistente")
        if order["status"] in {"created", "at_terminal"}:
            order["status"] = "canceled"
        return self._snapshot(provider_order_id, order)

    def refund(self, *, provider_payment_id: str, amount: Decimal,
               idempotency_key: str) -> ProviderPaymentSnapshot:
        for oid, order in self.orders.items():
            if order["payment_id"] == provider_payment_id:
                order["status"] = "refunded"
                return self._snapshot(oid, order)
        raise PaymentProviderError("pago inexistente")

    def verify_notification(self, *, headers: Mapping[str, str],
                            query: Mapping[str, str], body: bytes) -> bool:
        lowered = {str(k).lower(): str(v) for k, v in headers.items()}
        expected = hmac.new(self.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(lowered.get("x-fake-signature", ""), expected)

    # ── control de las pruebas ─────────────────────────────────────────────
    def set_status(self, provider_order_id: str, external_status: str, *,
                   payment_id: str | None = None, amount: Decimal | None = None,
                   currency: str | None = None, status_detail: str | None = None,
                   collector_id: str | None = None) -> None:
        order = self.orders[provider_order_id]
        order["status"] = external_status
        order["status_detail"] = status_detail
        if payment_id is not None:
            order["payment_id"] = payment_id
        if amount is not None:
            order["amount"] = amount
        if currency is not None:
            order["currency"] = currency
        if collector_id is not None:
            order["collector_id"] = collector_id

    def approve_by_reference(self, external_reference: str, *, payment_id: str) -> str:
        oid = next(oid for oid, o in self.orders.items()
                   if o["external_reference"] == external_reference)
        self.set_status(oid, "processed", payment_id=payment_id, status_detail="accredited")
        return oid

    @staticmethod
    def _snapshot(order_id: str, order: dict) -> ProviderPaymentSnapshot:
        return ProviderPaymentSnapshot(
            provider_order_id=order_id,
            status=translate_status(order["status"], order["status_detail"]),
            external_status=order["status"], provider_payment_id=order["payment_id"],
            amount=order["amount"], currency=order["currency"],
            external_reference=order["external_reference"],
            status_detail=order["status_detail"], collector_id=order["collector_id"])
