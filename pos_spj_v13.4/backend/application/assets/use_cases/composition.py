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
from backend.application.assets.use_cases.maintenance_use_cases import (
    AddWorkOrderTaskUseCase,
    ApproveMaintenanceWorkOrderUseCase,
    AssignMaintenanceWorkOrderUseCase,
    CancelMaintenanceWorkOrderUseCase,
    CloseMaintenanceWorkOrderUseCase,
    CompleteMaintenanceWorkOrderUseCase,
    CompleteWorkOrderTaskUseCase,
    CreateCorrectiveWorkOrderUseCase,
    CreateMaintenancePlanUseCase,
    GenerateMaintenanceWorkOrderUseCase,
    PauseMaintenanceWorkOrderUseCase,
    RecordWorkOrderResourceUseCase,
    StartMaintenanceWorkOrderUseCase,
    UpdateMaintenancePlanUseCase,
)
from backend.application.assets.use_cases.meter_use_cases import (
    RecordMeterReadingUseCase,
    RegisterAssetMeterUseCase,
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
    # SDLC-ASSET-016: planes y órdenes de trabajo (§66) y su ejecución (§22).
    "create_maintenance_plan": CreateMaintenancePlanUseCase,
    "update_maintenance_plan": UpdateMaintenancePlanUseCase,
    "generate_work_order": GenerateMaintenanceWorkOrderUseCase,
    "create_corrective_work_order": CreateCorrectiveWorkOrderUseCase,
    "approve_work_order": ApproveMaintenanceWorkOrderUseCase,
    "assign_work_order": AssignMaintenanceWorkOrderUseCase,
    "start_work_order": StartMaintenanceWorkOrderUseCase,
    "pause_work_order": PauseMaintenanceWorkOrderUseCase,
    "complete_work_order": CompleteMaintenanceWorkOrderUseCase,
    "close_work_order": CloseMaintenanceWorkOrderUseCase,
    "cancel_work_order": CancelMaintenanceWorkOrderUseCase,
    "add_work_order_task": AddWorkOrderTaskUseCase,
    "complete_work_order_task": CompleteWorkOrderTaskUseCase,
    "record_work_order_resource": RecordWorkOrderResourceUseCase,
    # SDLC-ASSET-017: medidores y lecturas (§39).
    "register_meter": RegisterAssetMeterUseCase,
    "record_meter_reading": RecordMeterReadingUseCase,
}


#: Casos de uso de mantenimiento (reciben los lookups de RRHH y Compras).
MAINTENANCE_USE_CASE_NAMES = (
    "create_maintenance_plan",
    "update_maintenance_plan",
    "generate_work_order",
    "create_corrective_work_order",
    "approve_work_order",
    "assign_work_order",
    "start_work_order",
    "pause_work_order",
    "complete_work_order",
    "close_work_order",
    "cancel_work_order",
    "add_work_order_task",
    "complete_work_order_task",
    "record_work_order_resource",
)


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

    from backend.application.assets.integrations.procurement_supplier_lookup import (
        ProcurementSupplierLookup,
    )

    employees = {"employee_lookup": HrEmployeeLookup(connection)}
    extra = {name: employees for name in ("assign_asset", "return_asset", "loan_asset",
                                          "return_loaned_asset")}
    # SDLC-ASSET-016: técnico por RRHH y proveedor externo por el maestro de Compras.
    maintenance = {"employee_lookup": employees["employee_lookup"],
                   "supplier_lookup": ProcurementSupplierLookup(connection)}
    extra.update({name: maintenance for name in MAINTENANCE_USE_CASE_NAMES})
    return extra


__all__ = ["AssetCommandContext", "AssetCommandService", "build_asset_command_service"]
