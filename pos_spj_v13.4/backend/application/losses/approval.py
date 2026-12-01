"""SDLC-LOSS-001 — revisión y aprobación de un expediente de merma.

Hasta aquí ``LossCase.approve()`` no tenía llamador: ninguna merma llegaba a
APPROVED y, como el posteo a inventario y la valuación lo exigen, nunca bajaba
stock ni llegaba al mayor.

Reglas (intent SDLC-LOSS-001 y decisiones 2026-11-02):

- aprobar exige ``MERMA.aprobar``; quien reportó no aprueba ni rechaza;
- si alguna línea supera el umbral (``losses.approval.manager_threshold_pct``,
  5 % del stock del producto en el almacén por omisión, ajustable) se exige
  además ``MERMA.aprobar_sobre_limite`` (gerente);
- aprobar descarga el inventario (si la clasificación lo requiere) y valúa al
  costo vigente, lo que pide a Finanzas UN asiento. Todo en una sola
  transacción: si algo falla, el expediente sigue como estaba;
- idempotente por ``operation_id``: reintentar devuelve el resultado original.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from backend.application.losses.execution_context import LossExecutionContext
from backend.application.losses.loss_inventory_integration import (
    PostLossInventoryCommand,
    RequestLossInventoryCommand,
)
from backend.application.losses.permissions import LossPermissions
from backend.application.losses.valuation import ValuationLineInput, ValueLossCaseCommand
from backend.domain.losses.events import LossEvents, build_loss_event
from backend.domain.losses.exceptions import (
    LossInvariantError,
    LossSegregationOfDutiesError,
)
from backend.domain.losses.valuation import CostBasis, CostReferenceType
from backend.shared.ids import derived_uuidv7, validate_uuidv7

THRESHOLD_SETTING_KEY = "losses.approval.manager_threshold_pct"
_HUNDRED = Decimal("100")
_PENDING = ("SUBMITTED", "UNDER_REVIEW")


@dataclass(frozen=True)
class ApproveLossCommand:
    operation_id: str
    loss_case_id: str
    context: LossExecutionContext
    reason: str


@dataclass(frozen=True)
class LossDecisionResult:
    case_id: str
    status: str
    replayed: bool = False


def _default_cost_reader(connection):
    from backend.application.pricing.queries.pricing_read_facade import PricingReadFacade
    return PricingReadFacade(connection)


def default_threshold_reader(connection):
    """Umbral vigente (parámetro gobernado, por sucursal o global)."""
    def read(branch_id: str) -> Decimal:
        from backend.application.settings.configuration_reader import ConfigurationReader
        from backend.domain.settings.enums import ScopeType
        value = ConfigurationReader(connection).get(
            THRESHOLD_SETTING_KEY, context={ScopeType.BRANCH: branch_id})
        return Decimal(str(value))
    return read


class LossApprovalService:
    def __init__(self, repository, authorization, *, inventory, valuation,
                 cost_reader_factory=None, threshold_reader=None) -> None:
        self._repository = repository
        self._authorization = authorization
        self._inventory = inventory
        self._valuation = valuation
        self._cost_reader_factory = cost_reader_factory or _default_cost_reader
        self._threshold_reader = threshold_reader or default_threshold_reader(
            repository.connection)

    # ── consulta ──────────────────────────────────────────────────────────
    def pending(self, context: LossExecutionContext) -> list[dict]:
        self._authorization.require(context.actor_user_id, LossPermissions.PENDING_VIEW)
        return self._repository.pending_cases(context.active_branch_id)

    # ── comandos ──────────────────────────────────────────────────────────
    def approve(self, command: ApproveLossCommand) -> LossDecisionResult:
        replay = self._replay(command.operation_id)
        if replay:
            return replay
        actor = command.context.actor_user_id
        self._authorization.require(actor, LossPermissions.APPROVE)
        case = self._pending_case(command)
        if case["reported_by_user_id"] == actor:
            raise LossSegregationOfDutiesError(
                "Quien reportó la merma no puede aprobarla")
        lines = self._repository.lines(case["id"])
        if not lines:
            raise LossInvariantError("El expediente no tiene líneas")
        # Aprobar descarga y valúa: el aprobador necesita también esos permisos,
        # y se comprueban ANTES de cambiar nada.
        if case["requires_inventory_posting"]:
            self._authorization.require(actor, LossPermissions.POST_INVENTORY)
        self._authorization.require(actor, LossPermissions.VALUE_LOSS)

        threshold = self._threshold_reader(case["branch_id"])
        share = self._max_stock_share(case, lines)
        permission = LossPermissions.APPROVE
        if share > threshold:
            self._authorization.require(actor, LossPermissions.APPROVE_OVER_LIMIT)
            permission = LossPermissions.APPROVE_OVER_LIMIT
        valuation_lines = self._valuation_lines(case, lines)

        reason = command.reason.strip() or "Aprobación de merma"
        event = build_loss_event(
            LossEvents.LOSS_CASE_APPROVED, operation_id=command.operation_id,
            entity_id=case["id"], branch_id=case["branch_id"],
            warehouse_id=case["warehouse_id"], user_id=actor,
            stock_share_pct=share, threshold_pct=threshold, permission_code=permission)
        op = command.operation_id
        with self._repository.transaction():
            self._repository.record_approval(
                case, operation_id=op, actor_user_id=actor, permission_code=permission,
                value_reference=share, approval_limit=threshold, reason=reason, event=event)
            status = "APPROVED"
            if case["requires_inventory_posting"]:
                self._inventory.request(RequestLossInventoryCommand(
                    derived_uuidv7(op, "loss-inventory-request"), case["id"], command.context))
                status = self._inventory.post(PostLossInventoryCommand(
                    derived_uuidv7(op, "loss-inventory-post"), case["id"],
                    command.context)).status.value
            self._valuation.value(ValueLossCaseCommand(
                derived_uuidv7(op, "loss-valuation"), case["id"], command.context,
                case["currency_code"], valuation_lines))
            self._repository.record_result(op, case["id"], "APPROVE_LOSS_CASE", status)
        return LossDecisionResult(case["id"], status)

    def reject(self, command: ApproveLossCommand) -> LossDecisionResult:
        replay = self._replay(command.operation_id)
        if replay:
            return replay
        actor = command.context.actor_user_id
        self._authorization.require(actor, LossPermissions.REJECT)
        case = self._pending_case(command)
        if case["reported_by_user_id"] == actor:
            raise LossSegregationOfDutiesError("Quien reportó la merma no puede rechazarla")
        if not command.reason.strip():
            raise LossInvariantError("El rechazo requiere un motivo")
        event = build_loss_event(
            LossEvents.LOSS_CASE_REJECTED, operation_id=command.operation_id,
            entity_id=case["id"], branch_id=case["branch_id"],
            warehouse_id=case["warehouse_id"], user_id=actor, reason=command.reason.strip())
        with self._repository.transaction():
            self._repository.record_rejection(case, operation_id=command.operation_id,
                                              actor_user_id=actor,
                                              reason=command.reason.strip(), event=event)
        return LossDecisionResult(case["id"], "REJECTED")

    # ── apoyo ─────────────────────────────────────────────────────────────
    def _replay(self, operation_id):
        validate_uuidv7(operation_id)
        found = self._repository.find_processed(operation_id)
        return LossDecisionResult(found[0], found[1], True) if found else None

    def _pending_case(self, command):
        validate_uuidv7(command.loss_case_id)
        case = self._repository.get_case(command.loss_case_id)
        if not case:
            raise LossInvariantError("Expediente de pérdida no encontrado")
        command.context.enforce_branch(case["branch_id"])
        command.context.enforce_warehouse(case["warehouse_id"])
        if case["status"] not in _PENDING:
            raise LossInvariantError(
                f"Sólo un expediente enviado o en revisión se decide; estado {case['status']}")
        return case

    def _max_stock_share(self, case, lines) -> Decimal:
        """Mayor % que representa una línea del stock de su producto en el almacén
        (cantidad o peso, según la línea). Sin stock, la línea cuenta como 100 %."""
        share = Decimal("0")
        for line in lines:
            by_weight = line["quantity"] == 0
            measure = line["weight"] if by_weight else line["quantity"]
            stock = self._repository.stock_on_hand(
                line["product_id"], case["branch_id"], case["warehouse_id"],
                by_weight=by_weight)
            pct = _HUNDRED if stock <= 0 else measure / stock * _HUNDRED
            share = max(share, pct)
        return share.quantize(Decimal("0.01"))

    def _valuation_lines(self, case, lines) -> tuple[ValuationLineInput, ...]:
        reader = self._cost_reader_factory(self._repository.connection)
        result = []
        for line in lines:
            cost = reader.unit_cost(line["product_id"], case["branch_id"])
            if cost is None:
                raise LossInvariantError(
                    f"El producto {line['product_id']} no tiene costo vigente; "
                    "regístralo en Costos antes de aprobar la merma")
            by_weight = line["quantity"] == 0
            result.append(ValuationLineInput(
                line["id"], CostReferenceType.INVENTORY_AVERAGE, line["product_id"],
                CostBasis.WEIGHT if by_weight else CostBasis.QUANTITY,
                line["weight"] if by_weight else line["quantity"], Decimal(str(cost))))
        return tuple(result)
