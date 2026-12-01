"""Prueba de entrega y ubicación en ruta (SDLC-ORD-007).

Decisiones del responsable (2026-11-02):

- La evidencia que exige el negocio es un PIN de 4 dígitos cuando el monto del
  pedido es mayor a 500, y ese monto es configurable (`DEFAULT_PIN_THRESHOLD` es
  sólo el valor de fábrica; cada sucursal lo cambia en Pedidos → Configuración).
- La posición del repartidor se registra durante toda la ruta, no sólo al llegar.

El PIN lo emite el servidor y lo recibe el cliente; el repartidor sólo lo teclea.
Por eso aquí nunca se confía en un booleano «PIN verificado» que mande el
teléfono: se compara contra el hash guardado en el job de entrega.
"""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal

from backend.domain.orders_delivery.enums import DeliveryStatus
from backend.domain.orders_delivery.exceptions import (
    DeliveryPinInvalidError,
    DeliveryPinRequiredError,
    InvalidDriverLocationError,
)

#: Monto de fábrica a partir del cual (estrictamente mayor) se exige el PIN.
DEFAULT_PIN_THRESHOLD = Decimal("500")
PIN_LENGTH = 4


class DeliveryPinPolicy:
    @staticmethod
    def requires_pin(order_total: Decimal, threshold: Decimal) -> bool:
        return Decimal(str(order_total)) > Decimal(str(threshold))

    @staticmethod
    def hash_pin(delivery_job_id: str, pin: str) -> str:
        return hashlib.sha256(f"{delivery_job_id}:{pin}".encode("utf-8")).hexdigest()

    @classmethod
    def verify(cls, *, delivery_job_id: str, pin: str | None, pin_hash: str) -> None:
        """Lanza si falta el PIN o no coincide. Sólo se llama si hay PIN emitido."""
        pin = (pin or "").strip()
        if not pin:
            raise DeliveryPinRequiredError(
                "Esta entrega exige el PIN de 4 dígitos que recibió el cliente")
        if not (len(pin) == PIN_LENGTH and pin.isdigit()) or not hmac.compare_digest(
                cls.hash_pin(delivery_job_id, pin), pin_hash):
            raise DeliveryPinInvalidError("El PIN de entrega no coincide")


class DriverLocationPolicy:
    #: Cada cuánto manda la PWA un punto mientras el repartidor está en ruta.
    PING_INTERVAL_SECONDS = 60
    #: Cuántos días se conservan los puntos (privacidad); los más viejos se purgan.
    RETENTION_DAYS = 30
    #: Estados de un job que cuentan como «en ruta».
    ROUTE_STATUSES: frozenset[DeliveryStatus] = frozenset({
        DeliveryStatus.DISPATCHED, DeliveryStatus.IN_TRANSIT, DeliveryStatus.ARRIVED,
        DeliveryStatus.DELIVERY_ATTEMPT, DeliveryStatus.RETURNING,
    })

    @staticmethod
    def validate(latitude, longitude, accuracy_meters) -> None:
        try:
            lat, lon = float(latitude), float(longitude)
        except (TypeError, ValueError) as exc:
            raise InvalidDriverLocationError("Coordenadas no numéricas") from exc
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise InvalidDriverLocationError(f"Coordenadas fuera de rango: {lat}, {lon}")
        if accuracy_meters is not None and accuracy_meters < 0:
            raise InvalidDriverLocationError("La precisión no puede ser negativa")
