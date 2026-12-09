"""Composición de los casos de uso de Activos para el escritorio (SDLC-ASSET-011).

La UI no toca repositorios: el shell pide aquí ``AssetCommandService``, igual
que pide los servicios de consulta (``build_asset_query_services``). Cada
caso de uso recibe la política con el verificador de la sesión, el
resolvedor de alcance común y la pasada post-commit del outbox.
"""

from __future__ import annotations

from typing import Any

from backend.application.assets.authorization import AssetAuthorizationPolicy
from backend.application.assets.outbox_dispatcher import drain_asset_outbox
from backend.application.assets.use_cases.base import AssetCommandContext
from backend.application.assets.use_cases.custody_use_cases import (
    AssignAssetUseCase,
    LoanAssetUseCase,
    ReturnAssetUseCase,
    ReturnLoanedAssetUseCase,
)
from backend.application.assets.use_cases.transfer_use_cases import (
    ApproveAssetTransferUseCase,
    CancelAssetTransferUseCase,
    PrepareAssetTransferUseCase,
    ReceiveTransferredAssetUseCase,
    RejectAssetTransferUseCase,
    RequestAssetTransferUseCase,
    ShipAssetTransferUseCase,
)
from backend.application.assets.use_cases.registry_use_cases import (
    ChangeAssetConditionUseCase,
    CommissionAssetUseCase,
    CreateAssetUseCase,
    ReactivateAssetUseCase,
    SuspendAssetUseCase,
    UpdateAssetUseCase,
)

#: Casos de uso que expone el servicio, por nombre. Los ítems siguientes
#: (custodia, transferencias, mantenimiento) agregan los suyos aquí.
REGISTRY_USE_CASES: dict[str, type] = {
    "create_asset": CreateAssetUseCase,
    "update_asset": UpdateAssetUseCase,
    "commission_asset": CommissionAssetUseCase,
    "suspend_asset": SuspendAssetUseCase,
    "reactivate_asset": ReactivateAssetUseCase,
    "change_condition": ChangeAssetConditionUseCase,
    # SDLC-ASSET-014: custodia y préstamos (§65).
    "assign_asset": AssignAssetUseCase,
    "return_asset": ReturnAssetUseCase,
    "loan_asset": LoanAssetUseCase,
    "return_loaned_asset": ReturnLoanedAssetUseCase,
    # SDLC-ASSET-015: transferencias entre sucursales (§20, §65).
    "request_transfer": RequestAssetTransferUseCase,
    "approve_transfer": ApproveAssetTransferUseCase,
    "prepare_transfer": PrepareAssetTransferUseCase,
    "ship_transfer": ShipAssetTransferUseCase,
    "receive_transfer": ReceiveTransferredAssetUseCase,
    "reject_transfer": RejectAssetTransferUseCase,
    "cancel_transfer": CancelAssetTransferUseCase,
}


class AssetCommandService:
    """Fachada de escritura: ``service.use_case("create_asset").execute(ctx, ...)``."""

    def __init__(self, *, uow_factory, authorization, scope_resolver, after_commit=None,
                 use_cases: dict[str, type] | None = None, extra: dict[str, Any] | None = None):
        self._args = (uow_factory, authorization, scope_resolver)
        self._after_commit = after_commit
        self._classes = dict(REGISTRY_USE_CASES if use_cases is None else use_cases)
        self._extra = dict(extra or {})
        self._cache: dict[str, Any] = {}

    def use_case(self, name: str):
        if name not in self._cache:
            cls = self._classes[name]
            self._cache[name] = cls(*self._args, after_commit=self._after_commit,
                                    **self._extra.get(name, {}))
        return self._cache[name]

    def names(self) -> tuple[str, ...]:
        return tuple(self._classes)


def build_asset_command_service(connection, session_context=None, *, checker=None,
                                scope_resolver=None, bus=None) -> AssetCommandService:
    from backend.application.assets.scope_resolver import AssetScopeResolver
    from backend.application.assets.session_authorization import AssetSessionPermissionChecker
    from backend.infrastructure.db.repositories.assets import AssetsUnitOfWork

    authorization = AssetAuthorizationPolicy(
        checker or AssetSessionPermissionChecker(session_context))
    return AssetCommandService(
        uow_factory=lambda: AssetsUnitOfWork(connection),
        authorization=authorization,
        scope_resolver=scope_resolver or AssetScopeResolver.from_connection(connection),
        after_commit=lambda: drain_asset_outbox(connection, bus),
        extra=_extra_dependencies(connection),
    )


def _extra_dependencies(connection) -> dict[str, dict[str, Any]]:
    """Dependencias propias de algunos casos de uso (lookups de RRHH/Compras)."""
    from backend.application.assets.integrations.hr_employee_lookup import HrEmployeeLookup

    employees = {"employee_lookup": HrEmployeeLookup(connection)}
    return {name: employees for name in ("assign_asset", "return_asset", "loan_asset",
                                         "return_loaned_asset")}


__all__ = ["AssetCommandContext", "AssetCommandService", "build_asset_command_service"]
