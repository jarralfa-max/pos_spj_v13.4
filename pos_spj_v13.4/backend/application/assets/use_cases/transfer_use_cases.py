"""Transferencias de activos entre sucursales (§20, §65, SDLC-ASSET-015).

Solicitar → aprobar → preparar → enviar → recibir, con rechazo y cancelación.
La única vía para cambiar un activo de sucursal es recibir una transferencia
(``Asset.apply_transfer``); ``relocate()`` sólo mueve dentro de la sucursal.

Segregación de funciones (§84, en el dominio): quien solicita no aprueba, no
recibe ni rechaza al recibir. Alcance (decisión del usuario 2026-09-17 para
Transferencias): solicitar y aprobar exigen alcance sobre las DOS sucursales;
preparar, enviar y cancelar, sobre el origen; recibir y rechazar en tránsito,
sobre el destino.

Bloqueo con mantenimiento (decisión del responsable 2026-12-09): no se envía
mientras una OT retiene al activo (en proceso, en pausa o esperando); antes de
enviar sí se puede solicitar, aprobar y preparar.
"""

from __future__ import annotations

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.use_cases.base import (
    AssetCommandContext,
    AssetUseCaseBase,
    Outcome,
)
from backend.application.assets.use_cases.registry_use_cases import _load, asset_snapshot
from backend.domain.assets.entities.asset_transfer import AssetTransfer
from backend.domain.assets.enums import AssetStatus, AssetTransferStatus
from backend.domain.assets.events import AssetEvents
from backend.domain.assets.exceptions import (
    AssetLocationNotFoundError,
    AssetTransferNotAllowedError,
    AssetTransferNotFoundError,
)
from backend.domain.assets.services.maintenance_transfer_policy import ensure_transfer_can_ship

ENTITY_TRANSFER = "TRANSFER"
#: Un activo con custodia o préstamo activo no se transfiere: primero se devuelve.
_TRANSFERABLE = frozenset({AssetStatus.AVAILABLE, AssetStatus.OUT_OF_SERVICE})


def _transfer_snapshot(transfer: AssetTransfer) -> dict:
    return {
        "status": transfer.status.value, "source_branch_id": transfer.source_branch_id,
        "destination_branch_id": transfer.destination_branch_id,
        "destination_location_id": transfer.destination_location_id,
        "approved_by": transfer.approved_by, "shipped_by": transfer.shipped_by,
        "received_by": transfer.received_by, "rejected_by": transfer.rejected_by,
        "returns_to_source": transfer.returns_to_source,
    }


class RequestAssetTransferUseCase(AssetUseCaseBase):
    operation_type = "ASSET_TRANSFER_REQUEST"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *, destination_branch_id: str,
                destination_location_id: str | None = None, notes: str = ""):
        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id)
            for branch in (asset.current_branch_id, destination_branch_id):
                self._require_branch_scope(ctx, AssetPermissions.TRANSFER_REQUEST, branch)
            if asset.status not in _TRANSFERABLE:
                raise AssetTransferNotAllowedError(
                    f"El activo no se puede transferir en estado {asset.status.value}"
                    " (devuelve primero la custodia o el préstamo)")
            if destination_location_id:
                location = uow.locations.get(destination_location_id)
                if location is None or location.branch_id != destination_branch_id:
                    raise AssetLocationNotFoundError(
                        "La ubicación de destino no pertenece a la sucursal de destino")
            transfer = AssetTransfer.create(
                asset.id, asset.current_branch_id, destination_branch_id, ctx.user_id,
                ctx.operation_id, source_location_id=asset.current_location_id,
                destination_location_id=destination_location_id, notes=notes or "")
            uow.transfers.save(transfer)
            self._record(uow, ctx, entity_type=ENTITY_TRANSFER, entity_id=transfer.id,
                         action="TRANSFER_REQUEST",
                         event_name=AssetEvents.ASSET_TRANSFER_REQUESTED, asset=asset,
                         after=_transfer_snapshot(transfer), transfer_id=transfer.id,
                         source_branch_id=transfer.source_branch_id,
                         destination_branch_id=destination_branch_id)
            return Outcome(transfer.id, f"Transferencia de {asset.asset_number} solicitada",
                           {"asset_id": asset.id})

        return self._run(ctx, AssetPermissions.TRANSFER_REQUEST, apply)


class _TransferStepUseCase(AssetUseCaseBase):
    permission: str = ""
    action: str = ""
    event_name: str = ""
    message: str = ""
    #: Sucursales sobre las que se exige alcance: "both", "source" o "destination".
    scope_on: str = "source"

    def _scope_branches(self, transfer: AssetTransfer) -> tuple[str, ...]:
        if self.scope_on == "both":
            return (transfer.source_branch_id, transfer.destination_branch_id)
        if self.scope_on == "destination":
            return (transfer.destination_branch_id,)
        return (transfer.source_branch_id,)

    def _step(self, uow, transfer: AssetTransfer, asset, ctx: AssetCommandContext,
              **kwargs) -> None:
        raise NotImplementedError

    def execute(self, ctx: AssetCommandContext, transfer_id: str, **kwargs):
        def apply(uow) -> Outcome:
            transfer = uow.transfers.get(transfer_id)
            if transfer is None:
                raise AssetTransferNotFoundError(f"No existe la transferencia {transfer_id}")
            for branch in self._scope_branches(transfer):
                self._require_branch_scope(ctx, self.permission, branch)
            asset = _load(uow, transfer.asset_id)
            before = {**_transfer_snapshot(transfer), "asset": asset_snapshot(asset)}
            self._step(uow, transfer, asset, ctx, **kwargs)
            uow.transfers.update(transfer)
            after = {**_transfer_snapshot(transfer), "asset": asset_snapshot(asset)}
            self._record(uow, ctx, entity_type=ENTITY_TRANSFER, entity_id=transfer.id,
                         action=self.action, event_name=self.event_name, asset=asset,
                         before=before, after=after, transfer_id=transfer.id,
                         source_branch_id=transfer.source_branch_id,
                         destination_branch_id=transfer.destination_branch_id,
                         status=transfer.status.value)
            return Outcome(transfer.id, self.message,
                           {"status": transfer.status.value, "asset_id": asset.id})

        return self._run(ctx, self.permission, apply)


class ApproveAssetTransferUseCase(_TransferStepUseCase):
    operation_type = "ASSET_TRANSFER_APPROVE"
    permission = AssetPermissions.TRANSFER_APPROVE
    action = "TRANSFER_APPROVE"
    event_name = AssetEvents.ASSET_TRANSFER_APPROVED
    message = "Transferencia aprobada"
    scope_on = "both"

    def _step(self, uow, transfer, asset, ctx) -> None:
        transfer.approve(ctx.user_id)


class PrepareAssetTransferUseCase(_TransferStepUseCase):
    operation_type = "ASSET_TRANSFER_PREPARE"
    permission = AssetPermissions.TRANSFER_PREPARE
    action = "TRANSFER_PREPARE"
    event_name = AssetEvents.ASSET_TRANSFER_PREPARED
    message = "Transferencia preparada"

    def _step(self, uow, transfer, asset, ctx) -> None:
        transfer.prepare()


class ShipAssetTransferUseCase(_TransferStepUseCase):
    operation_type = "ASSET_TRANSFER_SHIP"
    permission = AssetPermissions.TRANSFER_SHIP
    action = "TRANSFER_SHIP"
    event_name = AssetEvents.ASSET_TRANSFER_SHIPPED
    message = "Activo enviado"

    def _step(self, uow, transfer, asset, ctx, condition_out: str | None = None) -> None:
        # Decisión 2026-12-09: no sale mientras una OT retiene al activo en mantenimiento.
        ensure_transfer_can_ship(transfer, asset.asset_number,
                                 uow.work_orders.list_open_for_asset(asset.id))
        transfer.ship(ctx.user_id, condition_out or asset.condition.value)


class ReceiveTransferredAssetUseCase(_TransferStepUseCase):
    operation_type = "ASSET_TRANSFER_RECEIVE"
    permission = AssetPermissions.TRANSFER_RECEIVE
    action = "TRANSFER_RECEIVE"
    event_name = AssetEvents.ASSET_TRANSFER_RECEIVED
    message = "Activo recibido en la sucursal de destino"
    scope_on = "destination"

    def _step(self, uow, transfer, asset, ctx, condition_in: str | None = None) -> None:
        transfer.receive(ctx.user_id, condition_in)
        asset.apply_transfer(transfer)          # única vía para cambiar de sucursal (§20)
        uow.assets.update(asset)


class RejectAssetTransferUseCase(_TransferStepUseCase):
    operation_type = "ASSET_TRANSFER_REJECT"
    permission = AssetPermissions.TRANSFER_REJECT
    action = "TRANSFER_REJECT"
    event_name = AssetEvents.ASSET_TRANSFER_REJECTED
    message = "Transferencia rechazada"

    def _scope_branches(self, transfer: AssetTransfer) -> tuple[str, ...]:
        # En tránsito se rechaza al recibir (destino); antes, quien aprueba (ambas).
        if transfer.status is AssetTransferStatus.IN_TRANSIT:
            return (transfer.destination_branch_id,)
        return (transfer.source_branch_id, transfer.destination_branch_id)

    def _step(self, uow, transfer, asset, ctx) -> None:
        transfer.reject(ctx.reason, rejected_by=ctx.user_id)


class CancelAssetTransferUseCase(_TransferStepUseCase):
    operation_type = "ASSET_TRANSFER_CANCEL"
    permission = AssetPermissions.TRANSFER_CANCEL
    action = "TRANSFER_CANCEL"
    event_name = AssetEvents.ASSET_TRANSFER_CANCELLED
    message = "Transferencia cancelada"

    def _step(self, uow, transfer, asset, ctx) -> None:
        transfer.cancel(ctx.reason)
