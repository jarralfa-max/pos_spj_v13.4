"""PurchaseReceiptHandler (Inventory context) — canonical procurement→stock inflow.

Consumes a procurement goods-receipt event (GOODS_RECEIPT_COMPLETED /
DIRECT_PURCHASE_RECEIVED) and posts a PURCHASE_RECEIPT movement to the canonical
ledger through PostInventoryMovementUseCase. This is the INV-19 reframing of the
PUR-13 stock-entry handlers onto the born-clean ledger (§34 procurement bridge):

- **Cost reference**: each line's unit_cost is carried on the ledger line, so
  Finance can value the receipt without Inventory computing money.
- **Quality**: a line (or the whole receipt) may land in a non-sellable bucket —
  PENDING_INSPECTION / QUARANTINED — instead of AVAILABLE, so Quality gates it.
- **Lots/traceability**: a lot-coded line creates (idempotently) a canonical
  InventoryLot of PURCHASE origin and links the ledger line to it.

Idempotent by the event's operation_id (a replay short-circuits inside the use
case; lot creation is idempotent by product+code). NOT wired to the live bus:
the legacy stock path still owns stock until the INV-27 cutover, so wiring both
would double-count. Ready to subscribe at cutover.
"""

from __future__ import annotations

import logging

from backend.application.event_handlers.inventory._ingress import resolve_ingress
from backend.application.inventory.integration_grants import integration_use_case
from backend.application.inventory.use_cases.lot_use_cases import (
    RegisterInventoryLotUseCase,
)
from backend.application.inventory.use_cases.post_inventory_movement import (
    PostInventoryMovementUseCase,
)
from backend.domain.inventory.entities.inventory_movement import (
    InventoryMovement,
    InventoryMovementLine,
)
from backend.domain.inventory.enums import (
    InventoryStatus,
    LotOrigin,
    LotQualityStatus,
    MovementType,
)
from backend.shared.ids import derived_uuidv7

logger = logging.getLogger("spj.inventory.purchase_receipt")

_SOURCE_DOCUMENT_TYPE = "GOODS_RECEIPT"


class PurchaseReceiptHandler:
    event_name = "GOODS_RECEIPT_COMPLETED"

    def __init__(self, connection,
                 use_case: PostInventoryMovementUseCase | None = None,
                 lot_use_case: RegisterInventoryLotUseCase | None = None) -> None:
        self._conn = connection
        # Sin caso de uso inyectado se usa la concesión de Compras (PER-02):
        # antes era el default permisivo, que no revisaba nada.
        self._uc = use_case
        self._lot_uc = lot_use_case

    def handle(self, payload: dict) -> None:
        ingress, reason = resolve_ingress(payload)
        lines = payload.get("lines") or []
        if ingress is None or not lines:
            logger.warning("purchase receipt: payload inválido (%s); se ignora",
                           reason or "sin líneas")
            return
        user = ingress.actor_user_id
        document_id = str(payload.get("goods_receipt_id") or ingress.document_id)
        quality_hold = bool(payload.get("quality_hold"))

        built = [
            self._build_line(ln, operation_id=ingress.operation_id,
                             branch_id=ingress.branch_id, document_id=document_id,
                             user=user, quality_hold=quality_hold)
            for ln in lines
        ]
        built = [ln for ln in built if ln is not None]
        if not built:
            return

        movement = InventoryMovement.create(
            movement_type=MovementType.PURCHASE_RECEIPT, branch_id=ingress.branch_id,
            warehouse_id=ingress.warehouse_id, source_module="procurement",
            source_document_type=_SOURCE_DOCUMENT_TYPE, source_document_id=document_id,
            operation_id=ingress.operation_id, created_by_user_id=user, lines=built)
        uc = self._uc or integration_use_case(PostInventoryMovementUseCase, "procurement", user)
        result = uc.execute(self._conn, movement, actor_user_id=user)
        if not result.success and result.error_code == "PERMISSION_DENIED":
            # No se relanza (el bus no debe caer), pero tampoco se calla.
            logger.error("purchase receipt %s DENEGADA: %s", ingress.operation_id,
                         result.message)
        elif not result.success:
            logger.error("purchase receipt %s falló: %s", ingress.operation_id,
                         result.message)
            raise RuntimeError(result.message)

    # ── internals ────────────────────────────────────────────────────────────
    def _build_line(self, ln: dict, *, operation_id: str, branch_id: str,
                    document_id: str, user: str, quality_hold: bool):
        product_id = str(ln.get("product_id") or "")
        if not product_id:
            return None
        lot_id = ln.get("lot_id")
        lot_code = ln.get("lot_code")
        status = self._receipt_status(ln, quality_hold, product_id=product_id)
        if lot_code and not lot_id:
            lot_id = self._ensure_lot(
                product_id=product_id, lot_code=str(lot_code), ln=ln,
                operation_id=operation_id, branch_id=branch_id,
                document_id=document_id, user=user,
                released=status is InventoryStatus.AVAILABLE)
        return InventoryMovementLine.create(
            product_id=product_id, quantity=ln.get("quantity", 0),
            weight=ln.get("weight", 0), unit=ln.get("unit", "PZA"), lot_id=lot_id,
            to_location_id=ln.get("to_location_id") or ln.get("location_id"),
            to_status=status,
            unit_cost=ln.get("unit_cost"), reason_code=ln.get("reason_code"))

    def _ensure_lot(self, *, product_id: str, lot_code: str, ln: dict,
                    operation_id: str, branch_id: str, document_id: str,
                    user: str, released: bool = False) -> str | None:
        """`released` (auditoría de Producción 32cfbf, 2026-10-16): si el renglón
        entra DISPONIBLE (el producto no exige inspección y no hay retención) el
        lote nace LIBERADO. Antes todo lote de compra nacía «pendiente de
        inspección» aunque nadie fuera a inspeccionarlo, y Producción —que sólo
        reserva lotes liberados— no podía transformar nada comprado."""
        extra = {"quality_status": LotQualityStatus.RELEASED} if released else {}
        lot_uc = self._lot_uc or integration_use_case(
            RegisterInventoryLotUseCase, "procurement", user)
        res = lot_uc.execute(
            self._conn, product_id=product_id, lot_code=lot_code,
            origin_type=LotOrigin.PURCHASE,
            operation_id=derived_uuidv7(operation_id, f"lot:{product_id}:{lot_code}"),
            actor_user_id=user, supplier_lot_code=ln.get("supplier_lot_code"),
            expiration_date=ln.get("expiration_date") or ln.get("expiration"),
            origin_document_id=document_id or None, branch_id=branch_id, **extra)
        return res.entity_id if res.success else None

    def _receipt_status(self, ln: dict, quality_hold: bool, *,
                        product_id: str) -> InventoryStatus:
        status = ln.get("to_status")
        if status:
            return InventoryStatus(status)
        if ln.get("quality_hold") or quality_hold:
            return InventoryStatus.PENDING_INSPECTION
        if self._requires_inspection(product_id):
            return InventoryStatus.PENDING_INSPECTION
        return InventoryStatus.AVAILABLE

    def _requires_inspection(self, product_id: str) -> bool:
        """§P0-E: nobody ever set an explicit ``quality_hold`` flag on a
        receipt payload, so the gate was dead code — every receipt landed
        AVAILABLE immediately regardless of the product's own quality
        profile. This asks Products directly (§34, read-only, never the
        other way around) whether the product requires inspection."""
        try:
            from backend.application.products.queries.integration_query_services import (
                QualityProductConfigQueryService,
            )
            config = QualityProductConfigQueryService(self._conn).get(product_id)
        except Exception:
            logger.exception("purchase receipt: no se pudo leer el perfil de "
                             "calidad de %s; se asume sin inspección", product_id)
            return False
        return bool(config and config.inspection_required)


class DirectPurchaseReceiptHandler(PurchaseReceiptHandler):
    """Same stock effect for the direct-purchase (QR/express) receipt event."""

    event_name = "DIRECT_PURCHASE_RECEIVED"
