"""SDLC-CRM-001 — la cuenta de fidelidad de un cliente fusionado no se queda
huérfana.

Antes la fusión de Clientes no tocaba Fidelidad: los puntos del fusionado se
quedaban en una cuenta que ya nadie encontraba. Clientes llama a este caso de uso
(su puerto hacia Fidelidad) dentro de la misma transacción de la fusión:

* el fusionado no tiene cuenta → nada que mover;
* el superviviente no tiene cuenta → hereda la del fusionado completa (libro,
  membresías y estado);
* ambos tienen → lo que le QUEDA al fusionado se traspasa: por cada
  acumulación viva, un ``TRANSFER_OUT`` en su cuenta y un ``TRANSFER_IN`` en la
  del superviviente con el MISMO vencimiento y el MISMO valor del punto (FIFO,
  como ``LoyaltyBalancePolicy.fifo_remaining``); luego la cuenta del fusionado se
  cierra.

Se niega (y la fusión se revierte) si el fusionado tiene puntos apartados o por
liberar, o si alguna de las dos cuentas no puede recibir el movimiento: esos
puntos regresarían después a una cuenta cerrada.

Contabilidad: el puente Fidelidad→Finanzas (``integrations/finance_posting.py``)
lee el libro y ya trata ``TRANSFER_OUT`` como retiro de lo reconocido y
``TRANSFER_IN`` como reconocimiento al valor congelado en el movimiento; aquí no
se asienta nada a mano.
"""

from __future__ import annotations

from decimal import Decimal

from backend.application.loyalty.result import LoyaltyResult
from backend.application.loyalty.use_cases._base import _LoyaltyBaseUseCase
from backend.domain.loyalty.entities.loyalty_transaction import LoyaltyTransaction
from backend.domain.loyalty.enums import AccountStatus, TransactionStatus, TransactionType
from backend.domain.loyalty.events import SYSTEM_ACTOR_ID
from backend.domain.loyalty.policies.balance_policy import LoyaltyBalancePolicy
from backend.infrastructure.db.repositories.loyalty.unit_of_work import LoyaltyUnitOfWork
from backend.shared.ids import new_uuid

_SOURCE_MODULE = "customer_merge"
#: Acumulaciones que el FIFO considera vivas (mismo criterio que la política).
_LOT_TYPES = (TransactionType.EARN, TransactionType.BONUS, TransactionType.TRANSFER_IN,
              TransactionType.ADJUSTMENT)
_DEAD = (TransactionStatus.PENDING, TransactionStatus.REVERSED, TransactionStatus.CANCELLED,
         TransactionStatus.EXPIRED)


class TransferLoyaltyOnCustomerMergeUseCase(_LoyaltyBaseUseCase):
    """Sin permiso propio: lo invoca la fusión, que ya exigió la autorización en
    caliente. Deja rastro en ``audit_logs``."""

    def execute(self, connection, *, merged_customer_id: str, master_customer_id: str,
                actor_user_id: str, operation_id: str) -> LoyaltyResult:
        if not _table_exists(connection, "loyalty_accounts"):
            return LoyaltyResult.ok("sin fidelidad", operation_id=operation_id)
        with LoyaltyUnitOfWork(connection) as uow:
            source = uow.accounts.get_by_customer_id(merged_customer_id)
            if source is None:
                return LoyaltyResult.ok("sin cuenta de fidelidad", operation_id=operation_id)
            ledger = uow.transactions.list_for_account(source.id)
            if any(t.status is TransactionStatus.PENDING for t in ledger) or \
                    uow.transactions.list_reserved_for_account(source.id):
                return LoyaltyResult.fail(
                    "El cliente fusionado tiene puntos apartados o por liberar. Confirma o "
                    "libera esos movimientos antes de fusionar.", "VALIDATION",
                    operation_id=operation_id)
            target = uow.accounts.get_by_customer_id(master_customer_id)
            if target is None:
                uow.accounts.reassign_customer(source.id, master_customer_id)
                note, moved = "cuenta heredada del fusionado", LoyaltyBalancePolicy.balance(ledger)
            else:
                if target.status is AccountStatus.CLOSED:
                    return LoyaltyResult.fail(
                        "La cuenta de fidelidad del cliente que se conserva está cerrada: "
                        "no puede recibir los puntos del fusionado.", "VALIDATION",
                        operation_id=operation_id)
                balance = LoyaltyBalancePolicy.balance(ledger)
                if balance > 0 and source.status is not AccountStatus.ACTIVE:
                    return LoyaltyResult.fail(
                        "La cuenta de fidelidad del cliente fusionado está suspendida: "
                        "resuélvela antes de fusionar.", "VALIDATION", operation_id=operation_id)
                moved = self._transfer(uow, ledger, balance, source.id, target.id,
                                       master_customer_id, actor_user_id)
                if source.status is not AccountStatus.CLOSED:
                    source.close(f"Fusionado en {master_customer_id}")
                    uow.accounts.save(source)
                note = "puntos traspasados; cuenta del fusionado cerrada"
            self._audit(uow, "LOYALTY_ACCOUNT_MERGED", entity_id=source.id,
                        operation_id=operation_id, branch_id=SYSTEM_ACTOR_ID,
                        actor_user_id=actor_user_id, merged_customer_id=merged_customer_id,
                        master_customer_id=master_customer_id, points=str(moved), note=note)
        return LoyaltyResult.ok(note, entity_id=source.id, operation_id=operation_id,
                                points=str(moved))

    @staticmethod
    def _transfer(uow, ledger, balance: Decimal, source_id: str, target_id: str,
                  master_customer_id: str, actor_user_id: str) -> Decimal:
        """FIFO: lo más viejo ya se consumió, así que el saldo vive en las
        acumulaciones más nuevas. Se elige de la más nueva a la más vieja y se
        escribe en el orden original."""
        lots = sorted(
            (t for t in ledger if t.transaction_type in _LOT_TYPES and t.points_amount > 0
             and t.status not in _DEAD),
            key=lambda t: (t.created_at, t.id), reverse=True)
        pending = balance
        chunks: list[tuple[Decimal, LoyaltyTransaction | None]] = []
        for lot in lots:
            if pending <= 0:
                break
            take = min(lot.points_amount, pending)
            chunks.append((take, lot))
            pending -= take
        if pending > 0:  # saldo sin acumulación de origen (p. ej. una liberación)
            chunks.append((pending, None))
        # Se escriben de la más VIEJA a la más nueva: el FIFO del superviviente
        # ordena por (created_at, id) y debe consumir primero lo más viejo.
        chunks.reverse()
        moved = Decimal("0")
        for take, lot in chunks:
            common = dict(source_module=_SOURCE_MODULE,
                          source_document_type="CUSTOMER_MERGE",
                          source_document_id=lot.id if lot is not None else source_id,
                          reason_code=master_customer_id,
                          branch_id=getattr(lot, "branch_id", None),
                          created_by_user_id=actor_user_id,
                          point_value=getattr(lot, "point_value", None))
            uow.transactions.save(LoyaltyTransaction.transfer_out(
                loyalty_account_id=source_id, points_amount=-take, operation_id=new_uuid(),
                notes=f"Fusión en {master_customer_id}", **common))
            uow.transactions.save(LoyaltyTransaction.transfer_in(
                loyalty_account_id=target_id, points_amount=take, operation_id=new_uuid(),
                expires_at=getattr(lot, "expires_at", None),
                notes="Traspaso por fusión de clientes", **common))
            moved += take
        return moved


def _table_exists(connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
