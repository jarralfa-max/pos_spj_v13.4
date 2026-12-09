"""Vocabulario común de estados de operación (SDLC-ARQ-IDEM-005).

Cada entidad conserva sus estados propios (no se renombra nada); este módulo
es el CONTRATO que los traduce a cinco estados de negocio comunes, para que
conciliación, integraciones y la resolución de conflictos de sincronización
puedan razonar igual sobre una venta, un pago, un evento de outbox o un hecho
replicado:

* ``DRAFT``       — en captura; todavía no es un compromiso.
* ``PENDING``     — enviada/en curso; falta una confirmación (pago, despacho, central).
* ``CONFIRMED``   — aplicada y vigente.
* ``REJECTED``    — no se aplicó: cancelada antes de confirmarse, rechazada o
  agotó sus reintentos (requiere atención).
* ``COMPENSATED`` — se aplicó y después se revirtió con un movimiento compensatorio.

Un estado local que no esté en el mapa es un ERROR (``UnknownLocalStateError``):
adivinar escondería datos inconsistentes. Puro, sin dependencias.
"""

from __future__ import annotations

from enum import Enum
from types import MappingProxyType


class OperationState(str, Enum):
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    COMPENSATED = "COMPENSATED"


class UnknownLocalStateError(ValueError):
    """El estado local no tiene traducción al vocabulario común."""


_D, _P, _C, _R, _X = (OperationState.DRAFT, OperationState.PENDING,
                      OperationState.CONFIRMED, OperationState.REJECTED,
                      OperationState.COMPENSATED)

#: Mapa documentado por contexto. La clave es el nombre del contrato.
STATE_MAPS = MappingProxyType({
    # `sales.status` (SaleStatus). Una devolución PARCIAL deja la venta
    # vigente por lo no devuelto: sigue CONFIRMED; la total la compensa.
    "sales.sale": MappingProxyType({
        "DRAFT": _D, "ACTIVE": _D,
        "SUSPENDED": _P, "CHECKOUT_PENDING": _P, "PAYMENT_PENDING": _P,
        "COMPLETED": _C, "RETURNED_PARTIALLY": _C,
        "CANCELLED": _R,
        "RETURNED_FULLY": _X, "REVERSED": _X,
    }),
    # `payment_records.status` (Caja, migración 175).
    "cash.payment_record": MappingProxyType({
        "DRAFT": _D, "CONFIRMED": _C, "CANCELLED": _R, "REVERSED": _X,
    }),
    # Outbox transaccionales (`sales_outbox`, `cash_outbox`…): el hecho ya
    # ocurrió; lo que se traduce es su ENTREGA al consumidor.
    "outbox.event": MappingProxyType({
        "PENDING": _P, "PROCESSING": _P, "FAILED": _P,
        "DISPATCHED": _C, "DEAD_LETTER": _R,
    }),
    # `replication_outbox.state` (migración 350): entrega al servidor central.
    "sync.replication": MappingProxyType({
        "PENDING": _P, "IN_FLIGHT": _P, "RETRY": _P,
        "SYNCED": _C, "CONFLICT": _R, "DEAD": _R,
    }),
})


def operation_state(contract: str, local_state: str) -> OperationState:
    """El estado común de `local_state` según el mapa de `contract`."""
    mapa = STATE_MAPS.get(contract)
    if mapa is None:
        raise UnknownLocalStateError(f"Contrato sin mapa de estados: {contract!r}")
    try:
        return mapa[str(local_state)]
    except KeyError:
        raise UnknownLocalStateError(
            f"Estado {local_state!r} sin traducción en {contract!r}") from None
