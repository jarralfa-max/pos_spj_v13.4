"""SDLC-ASSET-008 — segregación de funciones y transiciones que no saltan el flujo.

- Solicitante ≠ aprobador en transferencia, orden de trabajo y capitalización.
- Una propuesta APPROVED (o POSTED) no se cancela desde Activos.
- Una transferencia en tránsito no se cancela: sólo se rechaza al recibir y el
  activo regresa a la sucursal de origen (decisión 2026-11-02).
- Cambiar de sucursal sólo es posible por una transferencia recibida.
- ``version`` se incrementa en cada mutación del activo.
- Pérdida/robo exige evidencia y emite un evento de alerta de auditoría.
"""

from decimal import Decimal

import pytest

from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.entities.asset_capitalization_proposal import (
    AssetCapitalizationProposal,
)
from backend.domain.assets.entities.asset_disposal_request import AssetDisposalRequest
from backend.domain.assets.entities.asset_transfer import AssetTransfer
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import (
    AssetCapitalizationProposalStatus,
    AssetCondition,
    AssetCriticality,
    AssetDisposalReason,
    AssetTransferStatus,
    MaintenanceType,
)
from backend.domain.assets.events import ALL_ASSET_EVENTS, AssetEvents
from backend.domain.assets.exceptions import (
    AssetCapitalizationProposalInvalidError,
    AssetDomainError,
    AssetTransferNotAllowedError,
    SegregationOfDutiesError,
)
from backend.domain.finance.value_objects.money import Money


def _asset() -> Asset:
    return Asset.create("ACT-000001", "Refrigerador", "cat-1", "op-1",
                        created_by_user_id="u1", origin_branch_id="br-1")


def _transfer_in_transit(asset_id: str = "asset-1") -> AssetTransfer:
    t = AssetTransfer.create(asset_id, "br-1", "br-2", "requester-1", "op-t",
                             destination_location_id="loc-dest")
    t.approve("approver-1")
    t.prepare()
    t.ship("shipper-1")
    return t


# ── solicitante ≠ aprobador ──────────────────────────────────────────────────
class TestSegregationOfDuties:
    def test_transfer_requester_cannot_approve(self):
        t = AssetTransfer.create("asset-1", "br-1", "br-2", "requester-1", "op-1")
        with pytest.raises(SegregationOfDutiesError):
            t.approve("requester-1")
        assert t.status is AssetTransferStatus.REQUESTED

    def test_work_order_creator_cannot_approve(self):
        wo = MaintenanceWorkOrder.create("WO-1", "asset-1", MaintenanceType.CORRECTIVE,
                                         "op-1", created_by_user_id="u1")
        wo.submit()
        with pytest.raises(SegregationOfDutiesError):
            wo.approve("u1")

    def test_capitalization_submitter_cannot_approve(self):
        p = AssetCapitalizationProposal.create("asset-1", "imp-1", Money(Decimal("100")),
                                               "mejora", "u1", "op-1")
        p.submit()
        p.begin_review()
        with pytest.raises(SegregationOfDutiesError):
            p.approve("u1")


# ── capitalización aprobada no se cancela ────────────────────────────────────
class TestCapitalizationCancel:
    def test_approved_proposal_cannot_be_cancelled(self):
        p = AssetCapitalizationProposal.create("asset-1", "imp-1", Money(Decimal("100")),
                                               "mejora", "u1", "op-1")
        p.submit()
        p.begin_review()
        p.approve("finance-1")
        with pytest.raises(AssetCapitalizationProposalInvalidError):
            p.cancel("ya no")
        assert p.status is AssetCapitalizationProposalStatus.APPROVED


# ── transferencia en tránsito ────────────────────────────────────────────────
class TestTransferInTransit:
    def test_in_transit_cannot_be_cancelled(self):
        t = _transfer_in_transit()
        with pytest.raises(AssetTransferNotAllowedError):
            t.cancel("ya no")
        assert t.status is AssetTransferStatus.IN_TRANSIT

    def test_in_transit_can_be_rejected_on_receipt_and_returns_to_origin(self):
        t = _transfer_in_transit()
        t.reject("no llegó completo", rejected_by="receiver-1")
        assert t.status is AssetTransferStatus.REJECTED
        assert t.rejected_by == "receiver-1"
        assert t.returns_to_source is True
        assert t.resulting_branch_id() == "br-1"

    def test_reject_on_receipt_requires_actor(self):
        t = _transfer_in_transit()
        with pytest.raises(AssetDomainError):
            t.reject("x")

    def test_requester_cannot_reject_on_receipt(self):
        t = _transfer_in_transit()
        with pytest.raises(SegregationOfDutiesError):
            t.reject("x", rejected_by="requester-1")


# ── sucursal sólo por transferencia ──────────────────────────────────────────
class TestBranchChangeOnlyByTransfer:
    def test_relocate_cannot_change_branch(self):
        a = _asset()
        with pytest.raises(AssetTransferNotAllowedError):
            a.relocate("br-2", "loc-9")
        assert a.current_branch_id == "br-1"

    def test_relocate_within_same_branch_is_allowed(self):
        a = _asset()
        a.relocate("br-1", "loc-9")
        assert a.current_location_id == "loc-9"

    def test_received_transfer_moves_branch(self):
        a = _asset()
        t = _transfer_in_transit(a.id)
        t.receive("receiver-1")
        a.apply_transfer(t)
        assert a.current_branch_id == "br-2"
        assert a.current_location_id == "loc-dest"

    def test_unreceived_transfer_does_not_move(self):
        a = _asset()
        t = _transfer_in_transit(a.id)
        with pytest.raises(AssetTransferNotAllowedError):
            a.apply_transfer(t)

    def test_transfer_of_another_asset_does_not_move(self):
        a = _asset()
        t = _transfer_in_transit("other-asset")
        t.receive("receiver-1")
        with pytest.raises(AssetTransferNotAllowedError):
            a.apply_transfer(t)


# ── version ──────────────────────────────────────────────────────────────────
class TestAssetVersion:
    def test_each_mutation_increments_version(self):
        a = _asset()
        assert a.version == 1
        a.commission()
        assert a.version == 2
        a.change_condition(AssetCondition.FAIR)
        assert a.version == 3
        a.change_criticality(AssetCriticality.HIGH)
        assert a.version == 4
        a.suspend("x")
        assert a.version == 5
        a.reactivate()
        assert a.version == 6
        a.relocate("br-1", "loc-2")
        assert a.version == 7


# ── pérdida / robo ───────────────────────────────────────────────────────────
class TestLossOrTheft:
    @pytest.mark.parametrize("reason", [AssetDisposalReason.LOSS, AssetDisposalReason.THEFT])
    def test_requires_evidence(self, reason):
        with pytest.raises(AssetDomainError):
            AssetDisposalRequest.create("asset-1", reason, "u1", "no aparece", "op-1",
                                        last_known_location_id="loc-1")

    @pytest.mark.parametrize("reason,event", [
        (AssetDisposalReason.LOSS, AssetEvents.ASSET_LOSS_REPORTED),
        (AssetDisposalReason.THEFT, AssetEvents.ASSET_THEFT_REPORTED),
    ])
    def test_emits_audit_alert(self, reason, event):
        assert event in ALL_ASSET_EVENTS
        req = AssetDisposalRequest.create("asset-1", reason, "u1", "no aparece", "op-1",
                                          last_known_location_id="loc-1",
                                          evidence_reference="acta-1")
        alert = req.audit_alert()
        assert alert is not None
        assert alert["event_name"] == event
        assert alert["asset_id"] == "asset-1"
        assert alert["operation_id"] == "op-1"
        assert alert["user_id"] == "u1"
        assert alert["evidence_reference"] == "acta-1"
        assert alert["last_known_location_id"] == "loc-1"

    def test_other_reasons_have_no_alert(self):
        req = AssetDisposalRequest.create("asset-1", AssetDisposalReason.OBSOLESCENCE, "u1",
                                          "vieja", "op-1")
        assert req.audit_alert() is None
