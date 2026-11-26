"""Adjustment use cases (INV-14): create → approve → post → reverse (§29).

Every adjustment carries a reason. Its magnitude is evaluated against the
configured limit: WITHIN → postable directly; REQUIRES_APPROVAL/EXCEEDS → needs an
approver (segregation: the creator may not approve). Posting splits the signed
deltas into ADJUSTMENT_IN / ADJUSTMENT_OUT movements on the ledger; a posted
adjustment is undone only by a reversal. An approved count variance becomes an
adjustment (CreateAdjustmentFromCount), closing the count loop.
"""

from __future__ import annotations

import json
import sqlite3
from decimal import ROUND_HALF_UP, Decimal

from backend.application.inventory.authorization import InventoryAuthorizationPolicy
from backend.application.inventory.execution_context import InventoryExecutionContext
from backend.application.inventory.permissions import InventoryPermissions
from backend.application.inventory.result import InventoryResult
from backend.application.inventory.services.movement_posting import post_movement
from backend.application.security.unwired_policy import unwired
from backend.domain.inventory.entities.adjustment import (
    InventoryAdjustment,
    InventoryAdjustmentLine,
)
from backend.domain.inventory.entities.inventory_movement import (
    InventoryMovement,
    InventoryMovementLine,
)
from backend.domain.inventory.enums import (
    AdjustmentReason,
    AdjustmentStatus,
    CountStatus,
    LimitDecision,
    MovementType,
)
from backend.domain.inventory.events import InventoryEvents, build_event_payload
from backend.domain.inventory.exceptions import (
    BranchScopeError,
    InventoryDomainError,
    InventoryPermissionDeniedError,
    SegregationOfDutiesError,
    WarehouseScopeError,
)
from backend.domain.inventory.policies.inventory_limit_policy import InventoryLimitPolicy
from backend.domain.inventory.policies.segregation_of_duties_policy import (
    SegregationOfDutiesPolicy,
)
from backend.domain.inventory.value_objects.authorization_grant import AuthorizationGrant
from backend.infrastructure.db.repositories.inventory.unit_of_work import (
    InventoryUnitOfWork,
)
from backend.shared.ids import derived_uuidv7


def _fail(exc, operation_id):
    code = ("PERMISSION_DENIED" if isinstance(exc, InventoryPermissionDeniedError)
            else "SEGREGATION_OF_DUTIES" if isinstance(exc, SegregationOfDutiesError)
            else "SCOPE_DENIED" if isinstance(exc, (BranchScopeError, WarehouseScopeError))
            else "INVENTORY_RULE_VIOLATION")
    return InventoryResult.fail(str(exc), code, operation_id=operation_id)


def _scope_fail(context, branch_id, warehouse_id, operation_id):
    """§5.3: valida sucursal/almacén contra el alcance del actor. Devuelve un
    InventoryResult de fallo (SCOPE_DENIED) o None si el alcance es válido / no hay
    contexto que aplicar."""
    if context is None:
        return None
    try:
        context.enforce_branch(branch_id)
        context.enforce_warehouse(warehouse_id)
    except (BranchScopeError, WarehouseScopeError) as exc:
        return _fail(exc, operation_id)
    return None


def _evaluate(uow, adjustment, actor_user_id) -> LimitDecision:
    limit = uow.limits.resolve(operation_kind="ADJUSTMENT", user_id=actor_user_id,
                               branch_id=adjustment.branch_id)
    return InventoryLimitPolicy().classify(adjustment.total_magnitude, limit)


def _post_deltas(uow, adjustment, *, base_op, actor_user_id, invert=False) -> None:
    from backend.application.inventory.queries.stock_location_resolver import (
        StockLocationResolver,
    )
    resolver = StockLocationResolver(uow.connection)
    pos, neg = [], []
    for line in adjustment.lines:
        q = line.quantity_delta * (-1 if invert else 1)
        w = line.weight_delta * (-1 if invert else 1)
        # SDLC-INV-003: sin ubicación, la regla única (nunca el id del almacén).
        loc = resolver.resolve(product_id=line.product_id, branch_id=adjustment.branch_id,
                               warehouse_id=adjustment.warehouse_id,
                               location_id=line.location_id, lot_id=line.lot_id)
        direction = q if q != 0 else w
        ml = InventoryMovementLine.create(
            product_id=line.product_id, quantity=abs(q), weight=abs(w), lot_id=line.lot_id,
            reason_code=adjustment.reason.value,
            to_location_id=loc if direction > 0 else None,
            from_location_id=loc if direction < 0 else None)
        (pos if direction > 0 else neg).append(ml)

    def _mv(mtype, lines, suffix):
        movement = InventoryMovement.create(
            movement_type=mtype, branch_id=adjustment.branch_id,
            warehouse_id=adjustment.warehouse_id, source_module="inventory",
            source_document_type="ADJUSTMENT", source_document_id=adjustment.id,
            operation_id=derived_uuidv7(base_op, f"{suffix}"), created_by_user_id=actor_user_id,
            lines=lines)
        post_movement(uow, movement, actor_user_id=actor_user_id)

    if pos:
        _mv(MovementType.ADJUSTMENT_IN, pos, "in")
    if neg:
        _mv(MovementType.ADJUSTMENT_OUT, neg, "out")


_CENT = Decimal("0.01")


def default_cost_reader(connection):
    """El costo vigente lo decide Costos/Precios (mismo lector que la merma por
    variación de rendimiento, ``yield_variance_case.py``)."""
    from backend.application.pricing.queries.pricing_read_facade import PricingReadFacade
    return PricingReadFacade(connection)


def _finance_operation_id(adjustment_id: str) -> str:
    """Una sola solicitud contable por ajuste: el reverso la encuentra por aquí."""
    return derived_uuidv7(adjustment_id, "finance")


def valuate_adjustment(adjustment, cost_reader) -> dict | None:
    """SDLC-INV-001: importe del ajuste al costo vigente (NETO de sus líneas).

    Devuelve los campos contables de la solicitud, o None si el neto es cero.
    Sin costo vigente para algún producto devuelve ``missing_cost_product_ids``
    en vez de importe: nunca un asiento en cero."""
    total = Decimal("0")
    missing: list[str] = []
    for line in adjustment.lines:
        measure = line.quantity_delta if line.quantity_delta != 0 else line.weight_delta
        if measure == 0:
            continue
        try:
            cost = cost_reader.unit_cost(line.product_id, adjustment.branch_id)
        except sqlite3.OperationalError:  # base sin el esquema de Costos/Precios
            cost = None
        if cost is None:
            missing.append(line.product_id)
            continue
        total += Decimal(str(measure)) * Decimal(str(cost))
    amount = abs(total).quantize(_CENT, rounding=ROUND_HALF_UP)
    if not missing and amount == 0:
        return None
    fields = {"adjustment_id": adjustment.id, "currency_code": "MXN",
              "direction": "INCREASE" if total > 0 else "DECREASE",
              "reason": adjustment.reason.value}
    if missing:
        fields["missing_cost_product_ids"] = sorted(set(missing))
    else:
        fields["amount"] = str(amount)
    return fields


def _enqueue_finance_recognition(uow, adjustment, cost_reader, *, actor_user_id) -> None:
    """Deja en el outbox la solicitud de asiento (``INVENTORY_ADJUSTMENT_REGISTERED``)
    en la misma transacción que el posteo. Si faltó costo, el despachador la
    vuelve a valuar antes de entregarla (``dispatch_inventory_outbox``)."""
    fields = valuate_adjustment(adjustment, cost_reader)
    if fields is None:
        return  # sin impacto financiero (neto cero)
    _enqueue(uow, InventoryEvents.INVENTORY_ADJUSTMENT_REGISTERED, adjustment,
             operation_id=_finance_operation_id(adjustment.id),
             actor_user_id=actor_user_id, extra=fields)


def _enqueue(uow, event_name, adjustment, *, operation_id, actor_user_id, extra) -> None:
    payload = build_event_payload(
        event_name, operation_id=operation_id, entity_id=adjustment.id,
        branch_id=adjustment.branch_id, warehouse_id=adjustment.warehouse_id,
        user_id=actor_user_id, **extra)
    payload["occurred_at"] = payload["timestamp"]
    uow.outbox.enqueue(event_id=payload["event_id"], event_name=event_name,
                       payload_json=json.dumps(payload), operation_id=operation_id)


class CreateAdjustmentUseCase:
    def __init__(self, authorization: InventoryAuthorizationPolicy | None = None) -> None:
        self._auth = authorization or unwired(InventoryAuthorizationPolicy)

    def execute(self, connection, *, folio: str, branch_id: str, warehouse_id: str,
                reason: AdjustmentReason, lines: list[dict], operation_id: str,
                actor_user_id: str, reason_note: str = "",
                source_count_id: str | None = None,
                context: InventoryExecutionContext | None = None) -> InventoryResult:
        try:
            self._auth.require(actor_user_id, InventoryPermissions.ADJUSTMENT_CREATE)
        except InventoryPermissionDeniedError as exc:
            return _fail(exc, operation_id)
        # §5.3: la sucursal/almacén enviados por la UI se validan contra el alcance.
        denied = _scope_fail(context, branch_id, warehouse_id, operation_id)
        if denied is not None:
            return denied
        try:
            adjustment = InventoryAdjustment.create(
                folio=folio, branch_id=branch_id, warehouse_id=warehouse_id, reason=reason,
                reason_note=reason_note, source_count_id=source_count_id,
                created_by_user_id=actor_user_id,
                lines=[InventoryAdjustmentLine.create(
                    product_id=str(ln["product_id"]), quantity_delta=ln.get("quantity_delta", 0),
                    weight_delta=ln.get("weight_delta", 0), location_id=ln.get("location_id"),
                    lot_id=ln.get("lot_id")) for ln in lines])
            with InventoryUnitOfWork(connection) as uow:
                decision = _evaluate(uow, adjustment, actor_user_id)
                if decision is not LimitDecision.WITHIN:
                    adjustment.require_approval()
                uow.adjustments.save(adjustment)
                uow.audit.record(entity_type="ADJUSTMENT", entity_id=adjustment.id,
                                 action="CREATED", user_id=actor_user_id,
                                 operation_id=operation_id, reason=reason.value,
                                 branch_id=branch_id, warehouse_id=warehouse_id)
        except InventoryDomainError as exc:
            return _fail(exc, operation_id)
        return InventoryResult.ok("Ajuste creado", entity_id=adjustment.id,
                                  operation_id=operation_id, status=adjustment.status.value,
                                  requires_approval=decision is not LimitDecision.WITHIN)


class ApproveAdjustmentUseCase:
    def __init__(self, authorization: InventoryAuthorizationPolicy | None = None) -> None:
        self._auth = authorization or unwired(InventoryAuthorizationPolicy)
        self._segregation = SegregationOfDutiesPolicy()

    def execute(self, connection, *, adjustment_id: str, operation_id: str,
                actor_user_id: str, reason: str = "",
                context: InventoryExecutionContext | None = None) -> InventoryResult:
        try:
            self._auth.require(actor_user_id, InventoryPermissions.ADJUSTMENT_APPROVE)
        except InventoryPermissionDeniedError as exc:
            return _fail(exc, operation_id)
        try:
            with InventoryUnitOfWork(connection) as uow:
                adjustment = uow.adjustments.get(adjustment_id)
                if adjustment is None:
                    return InventoryResult.fail("Ajuste no encontrado",
                                                "ADJUSTMENT_NOT_FOUND",
                                                operation_id=operation_id)
                # §5.3: el alcance se valida contra la sucursal/almacén reales del ajuste.
                denied = _scope_fail(context, adjustment.branch_id,
                                     adjustment.warehouse_id, operation_id)
                if denied is not None:
                    return denied
                # §5.4 fail-closed: sin usuario creador registrado NO se inventa una
                # identidad ("system"); el ajuste es inválido para aprobar.
                if not adjustment.created_by_user_id:
                    return InventoryResult.fail(
                        "El ajuste no tiene usuario creador registrado",
                        "ADJUSTMENT_CREATOR_REQUIRED", operation_id=operation_id)
                self._segregation.enforce_adjustment_creator_not_self_approving(
                    adjustment.created_by_user_id, actor_user_id,
                    requires_approval=True)
                adjustment.approve(user_id=actor_user_id)
                uow.adjustments.save(adjustment)
                uow.authorization_log.record(AuthorizationGrant(
                    permission_code=InventoryPermissions.ADJUSTMENT_APPROVE,
                    requested_by=adjustment.created_by_user_id,
                    authorized_by=actor_user_id, operation_id=operation_id,
                    reason=reason or adjustment.reason.value,
                    quantity=adjustment.total_magnitude))
        except (InventoryDomainError, SegregationOfDutiesError) as exc:
            return _fail(exc, operation_id)
        return InventoryResult.ok("Ajuste aprobado", entity_id=adjustment_id,
                                  operation_id=operation_id)


class PostAdjustmentUseCase:
    def __init__(self, authorization: InventoryAuthorizationPolicy | None = None, *,
                 cost_reader_factory=None) -> None:
        self._auth = authorization or unwired(InventoryAuthorizationPolicy)
        self._cost_reader_factory = cost_reader_factory or default_cost_reader

    def execute(self, connection, *, adjustment_id: str, operation_id: str,
                actor_user_id: str,
                context: InventoryExecutionContext | None = None) -> InventoryResult:
        try:
            self._auth.require(actor_user_id, InventoryPermissions.ADJUSTMENT_POST)
        except InventoryPermissionDeniedError as exc:
            return _fail(exc, operation_id)
        try:
            with InventoryUnitOfWork(connection) as uow:
                adjustment = uow.adjustments.get(adjustment_id)
                if adjustment is None:
                    return InventoryResult.fail("Ajuste no encontrado",
                                                "ADJUSTMENT_NOT_FOUND",
                                                operation_id=operation_id)
                # §5.3: el alcance se valida contra la sucursal/almacén reales del ajuste.
                denied = _scope_fail(context, adjustment.branch_id,
                                     adjustment.warehouse_id, operation_id)
                if denied is not None:
                    return denied
                if adjustment.status is AdjustmentStatus.POSTED:
                    return InventoryResult.ok("Ajuste ya posteado (idempotente)",
                                              entity_id=adjustment_id,
                                              operation_id=operation_id,
                                              already_processed=True)
                if adjustment.status is AdjustmentStatus.PENDING_APPROVAL:
                    return InventoryResult.fail("El ajuste requiere aprobación",
                                                "APPROVAL_REQUIRED",
                                                operation_id=operation_id)
                _post_deltas(uow, adjustment, base_op=operation_id,
                             actor_user_id=actor_user_id)
                adjustment.mark_posted()
                uow.adjustments.save(adjustment)
                payload = build_event_payload(
                    InventoryEvents.INVENTORY_ADJUSTMENT_POSTED, operation_id=operation_id,
                    entity_id=adjustment.id, branch_id=adjustment.branch_id,
                    warehouse_id=adjustment.warehouse_id, user_id=actor_user_id,
                    reason=adjustment.reason.value)
                uow.outbox.enqueue(
                    event_id=payload["event_id"],
                    event_name=InventoryEvents.INVENTORY_ADJUSTMENT_POSTED,
                    payload_json=json.dumps(payload), operation_id=operation_id)
                _enqueue_finance_recognition(
                    uow, adjustment, self._cost_reader_factory(connection),
                    actor_user_id=actor_user_id)
        except InventoryDomainError as exc:
            return _fail(exc, operation_id)
        return InventoryResult.ok("Ajuste posteado", entity_id=adjustment_id,
                                  operation_id=operation_id)


class ReverseAdjustmentUseCase:
    def __init__(self, authorization: InventoryAuthorizationPolicy | None = None) -> None:
        self._auth = authorization or unwired(InventoryAuthorizationPolicy)

    def execute(self, connection, *, adjustment_id: str, operation_id: str,
                actor_user_id: str, reason: str = "") -> InventoryResult:
        try:
            self._auth.require(actor_user_id, InventoryPermissions.ADJUSTMENT_REVERSE)
        except InventoryPermissionDeniedError as exc:
            return _fail(exc, operation_id)
        try:
            with InventoryUnitOfWork(connection) as uow:
                adjustment = uow.adjustments.get(adjustment_id)
                if adjustment is None:
                    return InventoryResult.fail("Ajuste no encontrado",
                                                "ADJUSTMENT_NOT_FOUND",
                                                operation_id=operation_id)
                # Idempotencia por operation_id: si este reverso ya posteó sus
                # movimientos (`{op}:in`/`{op}:out`), un reintento devuelve ok
                # idempotente en vez de NOT_POSTED (el estado ya es REVERSED).
                if (uow.ledger.find_by_operation_id(derived_uuidv7(operation_id, "in")) is not None
                        or uow.ledger.find_by_operation_id(derived_uuidv7(operation_id, "out"))
                        is not None):
                    return InventoryResult.ok("Ajuste ya reversado (idempotente)",
                                              entity_id=adjustment_id,
                                              operation_id=operation_id,
                                              already_processed=True)
                if adjustment.status is not AdjustmentStatus.POSTED:
                    return InventoryResult.fail("Solo un ajuste posteado puede reversarse",
                                                "NOT_POSTED", operation_id=operation_id)
                _post_deltas(uow, adjustment, base_op=operation_id,
                             actor_user_id=actor_user_id, invert=True)
                adjustment.mark_reversed()
                uow.adjustments.save(adjustment)
                uow.audit.record(entity_type="ADJUSTMENT", entity_id=adjustment.id,
                                 action="REVERSED", user_id=actor_user_id,
                                 operation_id=operation_id, reason=reason)
                # SDLC-INV-001: si el ajuste pidió asiento, su reverso lo revierte.
                if uow.outbox.exists_for_operation(
                        InventoryEvents.INVENTORY_ADJUSTMENT_REGISTERED,
                        _finance_operation_id(adjustment.id)):
                    _enqueue(uow, InventoryEvents.INVENTORY_ADJUSTMENT_REVERSED, adjustment,
                             operation_id=operation_id, actor_user_id=actor_user_id,
                             extra={"adjustment_id": adjustment.id,
                                    "reason": reason or "Reverso de ajuste"})
        except InventoryDomainError as exc:
            return _fail(exc, operation_id)
        return InventoryResult.ok("Ajuste reversado", entity_id=adjustment_id,
                                  operation_id=operation_id)


class CreateAdjustmentFromCountUseCase:
    """Turn an approved count's variances into a COUNT_VARIANCE adjustment (§27)."""

    def __init__(self, authorization: InventoryAuthorizationPolicy | None = None) -> None:
        self._auth = authorization or unwired(InventoryAuthorizationPolicy)

    def execute(self, connection, *, count_id: str, folio: str, operation_id: str,
                actor_user_id: str) -> InventoryResult:
        try:
            self._auth.require(actor_user_id, InventoryPermissions.ADJUSTMENT_CREATE)
        except InventoryPermissionDeniedError as exc:
            return _fail(exc, operation_id)
        try:
            with InventoryUnitOfWork(connection) as uow:
                count = uow.counts.get(count_id)
                if count is None:
                    return InventoryResult.fail("Conteo no encontrado", "COUNT_NOT_FOUND",
                                                operation_id=operation_id)
                if count.status is not CountStatus.APPROVED:
                    return InventoryResult.fail("El conteo debe estar aprobado",
                                                "COUNT_NOT_APPROVED",
                                                operation_id=operation_id)
                lines = [InventoryAdjustmentLine.create(
                    product_id=cl.product_id, quantity_delta=cl.variance_quantity,
                    weight_delta=cl.variance_weight, location_id=cl.location_id,
                    lot_id=cl.lot_id, reason_code="COUNT_VARIANCE")
                    for cl in count.lines if cl.has_variance]
                if not lines:
                    return InventoryResult.ok("Conteo sin varianzas; no requiere ajuste",
                                              operation_id=operation_id)
                adjustment = InventoryAdjustment.create(
                    folio=folio, branch_id=count.branch_id, warehouse_id=count.warehouse_id,
                    reason=AdjustmentReason.COUNT_VARIANCE, source_count_id=count.id,
                    created_by_user_id=actor_user_id, lines=lines)
                if _evaluate(uow, adjustment, actor_user_id) is not LimitDecision.WITHIN:
                    adjustment.require_approval()
                uow.adjustments.save(adjustment)
                count.mark_posted()
                uow.counts.save(count)
        except InventoryDomainError as exc:
            return _fail(exc, operation_id)
        return InventoryResult.ok("Ajuste creado desde conteo", entity_id=adjustment.id,
                                  operation_id=operation_id, status=adjustment.status.value)
