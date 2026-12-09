"""Casos de uso de Activos (SDLC-ASSET-011 en adelante)."""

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

__all__ = [
    "RecordMeterReadingUseCase",
    "RegisterAssetMeterUseCase",
    "AddWorkOrderTaskUseCase",
    "ApproveMaintenanceWorkOrderUseCase",
    "AssignMaintenanceWorkOrderUseCase",
    "CancelMaintenanceWorkOrderUseCase",
    "CloseMaintenanceWorkOrderUseCase",
    "CompleteMaintenanceWorkOrderUseCase",
    "CompleteWorkOrderTaskUseCase",
    "CreateCorrectiveWorkOrderUseCase",
    "CreateMaintenancePlanUseCase",
    "GenerateMaintenanceWorkOrderUseCase",
    "PauseMaintenanceWorkOrderUseCase",
    "RecordWorkOrderResourceUseCase",
    "StartMaintenanceWorkOrderUseCase",
    "UpdateMaintenancePlanUseCase",
    "ApproveAssetTransferUseCase",
    "CancelAssetTransferUseCase",
    "PrepareAssetTransferUseCase",
    "ReceiveTransferredAssetUseCase",
    "RejectAssetTransferUseCase",
    "RequestAssetTransferUseCase",
    "ShipAssetTransferUseCase",
    "AssetCommandContext",
    "AssignAssetUseCase",
    "LoanAssetUseCase",
    "ReturnAssetUseCase",
    "ReturnLoanedAssetUseCase",
    "ChangeAssetConditionUseCase",
    "CommissionAssetUseCase",
    "CreateAssetUseCase",
    "ReactivateAssetUseCase",
    "SuspendAssetUseCase",
    "UpdateAssetUseCase",
]
