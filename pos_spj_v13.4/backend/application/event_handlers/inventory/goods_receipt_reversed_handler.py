"""GoodsReceiptReversedHandler (Inventory context) — undo a canonical receipt.

Consumes GOODS_RECEIPT_REVERSED and reverses the PURCHASE_RECEIPT movement that
this receipt posted, by looking it up in the ledger by its source document
(GOODS_RECEIPT / document_id) and delegating to ReverseInventoryMovementUseCase.
The reversal projects the exact inverse balance effect (§6). Idempotent by the
reversal's own operation_id and a single-reversal guard in the use case. NOT
live-wired until the INV-27 cutover.
"""

from __future__ import annotations

import logging

from backend.application.inventory.integration_grants import integration_use_case
from backend.application.inventory.use_cases.reverse_inventory_movement import (
    ReverseInventoryMovementUseCase,
)
from backend.domain.inventory.enums import MovementStatus
from backend.infrastructure.db.repositories.inventory.unit_of_work import (
    InventoryUnitOfWork,
)
from backend.shared.ids import derived_uuidv7

logger = logging.getLogger("spj.inventory.goods_receipt_reversed")

_SOURCE_DOCUMENT_TYPE = "GOODS_RECEIPT"


class GoodsReceiptReversedHandler:
    event_name = "GOODS_RECEIPT_REVERSED"

    def __init__(self, connection,
                 use_case: ReverseInventoryMovementUseCase | None = None) -> None:
        self._conn = connection
        # Sin caso de uso inyectado: concesión del módulo origen (PER-02).
        self._uc = use_case

    def handle(self, payload: dict) -> None:
        operation_id = str(payload.get("operation_id") or payload.get("event_id") or "").strip()
        document_id = str(payload.get("goods_receipt_id") or payload.get("document_id") or "")
        # §5.4 fail-closed: el actor viene del evento, nunca se inventa "system".
        actor = str(payload.get("user_id") or payload.get("user")
                    or payload.get("usuario") or "").strip()
        if not operation_id or not document_id or not actor:
            logger.warning("goods receipt reversed: payload inválido "
                           "(operation_id/document_id/actor); se ignora")
            return
        with InventoryUnitOfWork(self._conn) as uow:
            movements = uow.ledger.list_for_document(_SOURCE_DOCUMENT_TYPE, document_id)
        target = next((m for m in movements
                       if m["status"] == MovementStatus.POSTED.value), None)
        if target is None:
            logger.info("goods receipt reversed: sin movimiento posteado para %s",
                        document_id)
            return
        reason = str(payload.get("reason") or "Reverso de recepción de compra")
        uc = self._uc or integration_use_case(
            ReverseInventoryMovementUseCase, "procurement", actor)
        result = uc.execute(
            self._conn, movement_id=target["id"],
            operation_id=derived_uuidv7(operation_id, "reversal"), actor_user_id=actor,
            reason=reason)
        if not result.success and result.error_code == "PERMISSION_DENIED":
            logger.error("goods receipt reversal %s DENEGADA: %s", operation_id,
                         result.message)
        elif not result.success and result.error_code != "ALREADY_REVERSED":
            logger.error("goods receipt reversal %s falló: %s", operation_id,
                         result.message)
            raise RuntimeError(result.message)
