"""Base común de los casos de uso de Activos (SDLC-ASSET-011).

Cada caso de uso, en este orden:

1. ``require()`` del permiso en el backend (la UI sólo oculta botones).
2. Abre la unidad de trabajo; si el ``operation_id`` ya se aplicó devuelve el
   resultado anterior (doble envío) y no muta nada (§88).
3. Valida el alcance de datos del usuario sobre la sucursal/activo (§83).
4. Muta, escribe la auditoría de §86 y encola el evento canónico en
   ``asset_outbox`` — todo en la MISMA transacción.
5. Registra la operación como procesada y confirma.
6. Después del commit, pide una pasada del despachador del outbox.

Activos nunca asienta ni paga (frontera de ``activos.md`` §2/§3).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from backend.application.assets.result import AssetResult
from backend.application.assets.scopes import (
    NO_ASSET_SCOPE,
    AssetDataScope,
    scope_covers_asset,
    scope_covers_branch,
)
from backend.domain.assets.events import build_event_payload
from backend.domain.assets.exceptions import (
    AssetConcurrencyError,
    AssetDomainError,
    AssetPermissionDeniedError,
    DuplicateOperationError,
    SegregationOfDutiesError,
)

logger = logging.getLogger("spj.assets.use_cases")


@dataclass(frozen=True, slots=True)
class AssetCommandContext:
    """Quién y desde dónde. ``branch_id`` es la sucursal de la sesión."""

    user_id: str
    operation_id: str
    branch_id: str | None = None
    workstation_id: str | None = None
    correlation_id: str | None = None
    reason: str = ""
    authorized_by: str | None = None


@dataclass(slots=True)
class Outcome:
    entity_id: str
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)


def error_code(exc: Exception) -> str:
    if isinstance(exc, AssetPermissionDeniedError):
        return "PERMISSION_DENIED"
    if isinstance(exc, SegregationOfDutiesError):
        return "SEGREGATION_OF_DUTIES"
    if isinstance(exc, DuplicateOperationError):
        return "DUPLICATE_OPERATION"
    if isinstance(exc, AssetConcurrencyError):
        return "CONCURRENCY"
    if type(exc).__name__.endswith("NotFoundError"):
        return "NOT_FOUND"
    return "INVALID"


class AssetUseCaseBase:
    #: Nombre estable de la operación (``asset_processed_operations.operation_type``).
    operation_type: str = ""

    def __init__(self, uow_factory: Callable[[], Any], authorization, scope_resolver=None, *,
                 after_commit: Callable[[], Any] | None = None) -> None:
        self._uow_factory = uow_factory
        self._auth = authorization
        self._scope_resolver = scope_resolver
        self._after_commit = after_commit

    # ── alcance (§83) ────────────────────────────────────────────────────────
    def _scope(self, user_id: str, permission: str) -> AssetDataScope:
        if self._scope_resolver is None:
            return NO_ASSET_SCOPE          # fallo cerrado
        return self._scope_resolver.resolve(user_id, permission)

    def _require_branch_scope(self, ctx: AssetCommandContext, permission: str,
                              branch_id: str | None) -> None:
        if not scope_covers_branch(self._scope(ctx.user_id, permission), branch_id):
            raise AssetPermissionDeniedError(
                "La sucursal está fuera de tu alcance para esta operación")

    def _require_asset_scope(self, ctx: AssetCommandContext, permission: str, asset) -> None:
        if not scope_covers_asset(self._scope(ctx.user_id, permission), asset):
            raise AssetPermissionDeniedError(
                "El activo está fuera de tu alcance para esta operación")

    # ── auditoría + evento en la misma transacción ──────────────────────────
    @staticmethod
    def _record(uow, ctx: AssetCommandContext, *, entity_type: str, entity_id: str,
                action: str, event_name: str | None, asset=None, before: dict | None = None,
                after: dict | None = None, branch_id: str | None = None,
                location_id: str | None = None, **event_extra) -> None:
        asset_id = getattr(asset, "id", None) or event_extra.pop("asset_id", None)
        branch = branch_id or getattr(asset, "current_branch_id", None) or ctx.branch_id
        location = location_id or getattr(asset, "current_location_id", None)
        uow.audit.record(
            entity_type=entity_type, entity_id=entity_id, action=action, user_id=ctx.user_id,
            operation_id=ctx.operation_id, correlation_id=ctx.correlation_id,
            asset_id=asset_id, authorized_by_user_id=ctx.authorized_by, before=before,
            after=after, reason=ctx.reason, branch_id=branch, location_id=location,
            workstation_id=ctx.workstation_id)
        if event_name:
            uow.outbox.enqueue_event(build_event_payload(
                event_name, operation_id=ctx.operation_id, asset_id=asset_id,
                entity_id=entity_id, asset_number=getattr(asset, "asset_number", None),
                branch_id=branch, location_id=location, user_id=ctx.user_id,
                authorized_by=ctx.authorized_by, correlation_id=ctx.correlation_id,
                **event_extra))

    # ── ciclo de una operación ──────────────────────────────────────────────
    def _replay(self, prior: dict, operation_id: str) -> AssetResult:
        if prior["operation_type"] != self.operation_type:
            return AssetResult.fail(
                "Ese identificador de operación ya se usó para otra operación",
                "DUPLICATE_OPERATION", operation_id=operation_id)
        return AssetResult.ok("La operación ya se había aplicado", entity_id=prior["entity_id"],
                              operation_id=operation_id, replayed=True)

    def _run(self, ctx: AssetCommandContext, permission: str | tuple[str, ...],
             apply: Callable[[Any], Outcome]) -> AssetResult:
        if not ctx.operation_id or not str(ctx.operation_id).strip():
            return AssetResult.fail("La operación requiere operation_id", "INVALID")
        try:
            for code in (permission if isinstance(permission, tuple) else (permission,)):
                self._auth.require(ctx.user_id, code)
            with self._uow_factory() as uow:
                prior = uow.operations.get(ctx.operation_id)
                if prior is not None:
                    return self._replay(prior, ctx.operation_id)
                outcome = apply(uow)
                uow.operations.record(ctx.operation_id, self.operation_type,
                                      outcome.entity_id, ctx.user_id)
        except DuplicateOperationError:
            # Otra estación aplicó la misma operación al mismo tiempo.
            with self._uow_factory() as uow:
                prior = uow.operations.get(ctx.operation_id)
            if prior is not None:
                return self._replay(prior, ctx.operation_id)
            return AssetResult.fail("La operación ya se aplicó", "DUPLICATE_OPERATION",
                                    operation_id=ctx.operation_id)
        except AssetDomainError as exc:
            return AssetResult.fail(str(exc), error_code(exc), operation_id=ctx.operation_id)
        self._publish_pending()
        return AssetResult.ok(outcome.message, entity_id=outcome.entity_id,
                              operation_id=ctx.operation_id, **outcome.data)

    def _publish_pending(self) -> None:
        if self._after_commit is None:
            return
        try:
            self._after_commit()
        except Exception:  # la entrega se reintenta en el ciclo de fondo
            logger.exception("No se pudo despachar el outbox de Activos tras el commit")
