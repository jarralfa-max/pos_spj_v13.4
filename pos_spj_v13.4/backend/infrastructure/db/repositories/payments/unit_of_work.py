"""PaymentsUnitOfWork — frontera transaccional del contexto Pagos.

Misma base que las demás (`TransactionalUnitOfWork`): anidada en la de otro
contexto abre un SAVEPOINT, y con `owns_transaction=False` se une a la
transacción de quien llama.
"""
from __future__ import annotations

from typing import Any

from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.infrastructure.db.repositories.payments.settlement_repository import (
    ProcessorSettlementRepository,
)
from backend.infrastructure.db.transaction import TransactionalUnitOfWork


class PaymentsUnitOfWork(TransactionalUnitOfWork):
    def __init__(self, connection: Any, *, owns_transaction: bool = True) -> None:
        self.connection = connection
        self._owns_transaction = owns_transaction
        self.intents = PaymentIntentRepository(connection)
        #: SDLC-PAY-019: conciliación de liquidaciones del procesador.
        self.settlements = ProcessorSettlementRepository(connection)
        self._completed = False
