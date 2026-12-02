"""Puerto canónico del proveedor de pagos (SDLC-PAY-007, ADR-MP-003).

El POS y Ventas nunca conocen endpoints, tokens ni esquemas HTTP del
proveedor: hablan con este puerto. Cada adaptador (Mercado Pago en PAY-009,
el falso de pruebas) traduce los estados externos a `PaymentIntentStatus`
con su capa anticorrupción ANTES de devolver un `ProviderPaymentSnapshot`.

Ninguna operación devuelve "aprobado" por crear: crear deja la intención
esperando, y el estado lo decide la consulta o el webhook verificado.

Puertos existentes, según la ADR-MP-003:
- `PaymentTerminalGateway.charge()` (Caja) no se extiende: un cobro de Point
  no es síncrono.
- `PaymentTerminalGatewayPort.is_ready()` (Dispositivos) se queda como salud
  del dispositivo.
- Los puertos del microservicio de WhatsApp se retiran en PAY-025/WA-004.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, Protocol, runtime_checkable

from backend.domain.payments.enums import PaymentIntentStatus


class PaymentProviderError(Exception):
    """El proveedor respondió con un error definitivo."""


class PaymentProviderUnavailableError(PaymentProviderError):
    """Timeout, red caída o respuesta perdida: el resultado es DESCONOCIDO."""


@dataclass(frozen=True, slots=True)
class ProviderOrder:
    provider_order_id: str
    checkout_url: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderPaymentSnapshot:
    """Lo que el proveedor dice HOY de una orden, ya traducido por la ACL."""

    provider_order_id: str | None
    status: PaymentIntentStatus
    external_status: str | None
    provider_payment_id: str | None
    amount: Decimal | None
    currency: str | None
    external_reference: str | None
    status_detail: str | None = None
    #: Cuenta cobradora (collector) según el proveedor; PAY-010 la compara.
    collector_id: str | None = None


@runtime_checkable
class PaymentProviderPort(Protocol):
    name: str

    def create_order(self, intent, *, idempotency_key: str) -> ProviderOrder: ...

    def get_order(self, *, provider_order_id: str | None,
                  external_reference: str) -> ProviderPaymentSnapshot | None: ...

    def cancel_order(self, *, provider_order_id: str,
                     idempotency_key: str) -> ProviderPaymentSnapshot: ...

    def refund(self, *, provider_payment_id: str, amount: Decimal,
               idempotency_key: str) -> ProviderPaymentSnapshot: ...

    def verify_notification(self, *, headers: Mapping[str, str],
                            query: Mapping[str, str], body: bytes) -> bool: ...
