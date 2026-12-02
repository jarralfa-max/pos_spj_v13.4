"""SDLC-ASSET-009 — validaciones de dominio de Activos incompletas o inalcanzables."""

import re
from datetime import date
from decimal import Decimal

import pytest

from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.entities.asset_document import AssetDocument
from backend.domain.assets.entities.asset_inspection import AssetInspection
from backend.domain.assets.entities.asset_insurance_policy import AssetInsurancePolicy
from backend.domain.assets.entities.asset_location import AssetLocation
from backend.domain.assets.entities.asset_physical_inventory_line import (
    AssetPhysicalInventoryLine,
)
from backend.domain.assets.entities.asset_tag import AssetTag
from backend.domain.assets.entities.inspection_checklist_template import (
    InspectionChecklistTemplate,
)
from backend.domain.assets.entities.maintenance_work_order import MaintenanceWorkOrder
from backend.domain.assets.enums import (
    AssetDocumentType,
    AssetInsuranceStatus,
    AssetLocationType,
    AssetScanResult,
    InspectionResponseType,
    InspectionResultStatus,
    InspectionType,
    MaintenanceProviderType,
    MaintenanceType,
)
from backend.domain.assets.exceptions import (
    AssetConditionInvalidError,
    AssetDomainError,
    InspectionStateInvalidError,
    InvalidMoneyError,
)
from backend.domain.finance.value_objects.money import Money

_SHA = "a" * 64


# ── ubicación raíz de empresa ────────────────────────────────────────────────
class TestCompanyRootLocation:
    def test_company_root_without_parent_or_branch(self):
        loc = AssetLocation.create(None, "EMP", "Empresa", AssetLocationType.COMPANY)
        assert loc.parent_location_id is None
        assert loc.branch_id is None

    def test_company_cannot_have_parent(self):
        with pytest.raises(AssetDomainError):
            AssetLocation.create(None, "EMP", "Empresa", AssetLocationType.COMPANY,
                                 parent_location_id="loc-x")

    def test_non_company_still_requires_branch(self):
        with pytest.raises(AssetDomainError):
            AssetLocation.create(None, "SUC", "Sucursal", AssetLocationType.BRANCH)


# ── escaneo idempotente ──────────────────────────────────────────────────────
class TestScanLineOperationId:
    def test_line_carries_operation_id(self):
        line = AssetPhysicalInventoryLine.create("count-1", "QR-1", AssetScanResult.FOUND,
                                                 "scanner-1", "op-scan-1", asset_id="a-1")
        assert line.operation_id == "op-scan-1"

    def test_line_requires_operation_id(self):
        with pytest.raises(AssetDomainError):
            AssetPhysicalInventoryLine.create("count-1", "QR-1", AssetScanResult.FOUND,
                                              "scanner-1", "", asset_id="a-1")


# ── token QR ─────────────────────────────────────────────────────────────────
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class TestQrPublicToken:
    def test_token_is_not_a_uuid(self):
        tag = AssetTag.create("asset-1", "TAG-1", "op-1")
        assert not _UUID_RE.match(tag.qr_public_token)
        assert len(tag.qr_public_token) >= 32

    def test_tokens_are_unique(self):
        tokens = {AssetTag.create("asset-1", "TAG-1", "op-1").qr_public_token for _ in range(50)}
        assert len(tokens) == 50


# ── seguro por vencer ────────────────────────────────────────────────────────
class TestInsuranceExpiring:
    def _policy(self) -> AssetInsurancePolicy:
        return AssetInsurancePolicy.create("asset-1", "Aseguradora", "POL-1",
                                           Money(Decimal("1000")), date(2026, 1, 1),
                                           date(2026, 12, 31), "op-1")

    def test_expiring_within_window(self):
        p = self._policy()
        p.refresh_status(as_of=date(2026, 12, 15))
        assert p.status is AssetInsuranceStatus.EXPIRING

    def test_expiring_is_stable_on_refresh(self):
        p = self._policy()
        p.refresh_status(as_of=date(2026, 12, 15))
        p.refresh_status(as_of=date(2026, 12, 16))
        assert p.status is AssetInsuranceStatus.EXPIRING

    def test_active_outside_window_and_expired_after(self):
        p = self._policy()
        p.refresh_status(as_of=date(2026, 6, 1))
        assert p.status is AssetInsuranceStatus.ACTIVE
        p.refresh_status(as_of=date(2027, 1, 1))
        assert p.status is AssetInsuranceStatus.EXPIRED

    def test_non_positive_value_is_invalid_money(self):
        with pytest.raises(InvalidMoneyError):
            AssetInsurancePolicy.create("asset-1", "A", "P", Money(Decimal("0")),
                                        date(2026, 1, 1), date(2026, 12, 31), "op-1")


# ── proveedor por garantía ───────────────────────────────────────────────────
class TestWarrantyProvider:
    def _scheduled(self, mtype=MaintenanceType.CORRECTIVE) -> MaintenanceWorkOrder:
        wo = MaintenanceWorkOrder.create("WO-1", "asset-1", mtype, "op-1",
                                         created_by_user_id="u1")
        wo.submit()
        wo.approve("approver-1")
        wo.schedule("2026-09-10T10:00:00")
        return wo

    def test_supplier_under_warranty(self):
        wo = self._scheduled()
        wo.assign(supplier_id="sup-1", under_warranty=True)
        assert wo.provider_type is MaintenanceProviderType.WARRANTY_PROVIDER

    def test_warranty_type_with_supplier(self):
        wo = self._scheduled(MaintenanceType.WARRANTY)
        wo.assign(supplier_id="sup-1")
        assert wo.provider_type is MaintenanceProviderType.WARRANTY_PROVIDER

    def test_under_warranty_requires_supplier(self):
        wo = self._scheduled()
        with pytest.raises(AssetDomainError):
            wo.assign(employee_id="tech-1", under_warranty=True)


# ── inspección contra plantilla ──────────────────────────────────────────────
class TestInspectionAgainstTemplate:
    def _template(self) -> InspectionChecklistTemplate:
        tpl = InspectionChecklistTemplate.create("Seguridad", InspectionType.SAFETY)
        tpl.add_item("¿Extintor vigente?", InspectionResponseType.BOOLEAN)
        tpl.add_item("Presión", InspectionResponseType.NUMBER)
        tpl.add_item("Estado", InspectionResponseType.CHOICE, choices=("BUENO", "MALO"))
        tpl.add_item("Comentario", InspectionResponseType.TEXT, required=False)
        return tpl

    def _inspection(self, tpl) -> AssetInspection:
        return AssetInspection.create("asset-1", InspectionType.SAFETY, "insp-1", "op-1",
                                      checklist_template_id=tpl.id)

    def _answer_all(self, insp, tpl, overrides=None):
        values = {0: "true", 1: "12.5", 2: "BUENO"}
        values.update(overrides or {})
        for idx, value in values.items():
            insp.answer(tpl.items[idx].id, value)

    def test_valid_answers_record(self):
        tpl = self._template()
        insp = self._inspection(tpl)
        self._answer_all(insp, tpl)
        insp.record_result(InspectionResultStatus.PASS_, template=tpl)
        assert insp.is_recorded()

    def test_template_required_when_inspection_has_one(self):
        tpl = self._template()
        insp = self._inspection(tpl)
        self._answer_all(insp, tpl)
        with pytest.raises(InspectionStateInvalidError):
            insp.record_result(InspectionResultStatus.PASS_)

    def test_other_template_rejected(self):
        tpl = self._template()
        insp = self._inspection(tpl)
        self._answer_all(insp, tpl)
        with pytest.raises(InspectionStateInvalidError):
            insp.record_result(InspectionResultStatus.PASS_, template=self._template())

    def test_missing_required_answer(self):
        tpl = self._template()
        insp = self._inspection(tpl)
        insp.answer(tpl.items[0].id, "true")
        with pytest.raises(InspectionStateInvalidError):
            insp.record_result(InspectionResultStatus.PASS_, template=tpl)
        assert not insp.is_recorded()

    def test_unknown_item(self):
        tpl = self._template()
        insp = self._inspection(tpl)
        self._answer_all(insp, tpl)
        insp.answer("item-ajeno", "x")
        with pytest.raises(InspectionStateInvalidError):
            insp.record_result(InspectionResultStatus.PASS_, template=tpl)

    @pytest.mark.parametrize("idx,value", [(0, "quizá"), (1, "doce"), (2, "REGULAR")])
    def test_value_must_match_response_type(self, idx, value):
        tpl = self._template()
        insp = self._inspection(tpl)
        self._answer_all(insp, tpl, {idx: value})
        with pytest.raises(InspectionStateInvalidError):
            insp.record_result(InspectionResultStatus.PASS_, template=tpl)


# ── documentos: hash ─────────────────────────────────────────────────────────
class TestDocumentHashAndMime:
    def _doc(self, *, mime="application/pdf", file_hash=_SHA):
        return AssetDocument.create("asset-1", AssetDocumentType.INVOICE, "ref", mime, 2048,
                                    file_hash, "u1", "op-1")

    def test_sha256_hex_accepted_and_normalized(self):
        doc = self._doc(file_hash="sha256:" + "AB" * 32)
        assert doc.file_hash == "ab" * 32

    @pytest.mark.parametrize("bad", ["hash", "sha256:abc", "z" * 64, "a" * 63])
    def test_hash_must_be_sha256_hex(self, bad):
        with pytest.raises(AssetDomainError):
            self._doc(file_hash=bad)

    @pytest.mark.parametrize("bad", ["pdf", "application", "application/", "/pdf", "a b/c"])
    def test_mime_must_be_type_subtype(self, bad):
        with pytest.raises(AssetDomainError):
            self._doc(mime=bad)


# ── excepciones declaradas que ahora se lanzan ───────────────────────────────
class TestDeclaredExceptionsAreRaised:
    def test_change_condition_rejects_unknown_value(self):
        a = Asset.create("ACT-1", "x", "cat-1", "op-1", origin_branch_id="br-1")
        with pytest.raises(AssetConditionInvalidError):
            a.change_condition("ROTO")
