"""AssetInspection — executed inspection against an asset (ASSET-7, §37).

The domain guards the inspection's lifecycle (answers before a result, one
result recorded once) and, when the inspection has a checklist template,
validates the answers against it before recording (SDLC-ASSET-009).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from backend.domain.assets.enums import (
    InspectionResponseType,
    InspectionResultStatus,
    InspectionType,
)
from backend.domain.assets.exceptions import AssetDomainError, InspectionStateInvalidError
from backend.shared.ids import new_uuid

if TYPE_CHECKING:
    from backend.domain.assets.entities.inspection_checklist_template import (
        InspectionChecklistItem,
        InspectionChecklistTemplate,
    )

_BOOLEAN_VALUES = frozenset({"true", "false", "si", "sí", "no", "1", "0"})


def _value_matches(item: "InspectionChecklistItem", value: str) -> bool:
    text = (value or "").strip()
    if not text:
        return not item.required
    kind = item.response_type
    if kind is InspectionResponseType.BOOLEAN:
        return text.lower() in _BOOLEAN_VALUES
    if kind is InspectionResponseType.NUMBER:
        try:
            return Decimal(text).is_finite()
        except InvalidOperation:
            return False
    if kind is InspectionResponseType.CHOICE:
        return text in item.choices
    return True  # TEXT / PHOTO / SIGNATURE: basta con que no esté vacío


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class InspectionAnswer:
    checklist_item_id: str
    value: str


@dataclass(slots=True)
class AssetInspection:
    id: str
    asset_id: str
    inspection_type: InspectionType
    inspector_user_id: str
    operation_id: str
    checklist_template_id: str | None = None
    scheduled_at: str | None = None
    executed_at: str | None = None
    result: InspectionResultStatus | None = None
    notes: str = ""
    answers: list[InspectionAnswer] = field(default_factory=list)
    created_at: str = field(default_factory=_utcnow)

    @classmethod
    def create(cls, asset_id: str, inspection_type: InspectionType, inspector_user_id: str,
               operation_id: str, *, checklist_template_id: str | None = None,
               scheduled_at: str | None = None) -> "AssetInspection":
        if not asset_id:
            raise AssetDomainError("AssetInspection.asset_id is required")
        if not inspector_user_id:
            raise AssetDomainError("AssetInspection.inspector_user_id is required")
        return cls(
            id=new_uuid(), asset_id=asset_id, inspection_type=inspection_type,
            inspector_user_id=inspector_user_id, operation_id=operation_id,
            checklist_template_id=checklist_template_id, scheduled_at=scheduled_at,
        )

    def is_recorded(self) -> bool:
        return self.result is not None

    def answer(self, checklist_item_id: str, value: str) -> None:
        if self.is_recorded():
            raise InspectionStateInvalidError(
                "No se pueden agregar respuestas a una inspección ya registrada")
        self.answers.append(InspectionAnswer(checklist_item_id, value))

    def validate_against(self, template: "InspectionChecklistTemplate") -> None:
        """SDLC-ASSET-009: las respuestas se validan contra su plantilla.

        Misma plantilla y tipo, sin reactivos ajenos ni repetidos, todos los
        obligatorios respondidos y cada valor acorde a su tipo de respuesta.
        """
        if template.id != self.checklist_template_id:
            raise InspectionStateInvalidError("La plantilla no corresponde a esta inspección")
        if template.inspection_type is not self.inspection_type:
            raise InspectionStateInvalidError(
                "El tipo de la plantilla no coincide con el de la inspección")
        items = {item.id: item for item in template.items}
        seen: set[str] = set()
        for answer in self.answers:
            item = items.get(answer.checklist_item_id)
            if item is None:
                raise InspectionStateInvalidError(
                    f"Respuesta a un reactivo que no está en la plantilla: {answer.checklist_item_id}")
            if answer.checklist_item_id in seen:
                raise InspectionStateInvalidError(
                    f"Reactivo respondido más de una vez: {item.question_text}")
            seen.add(answer.checklist_item_id)
            if not _value_matches(item, answer.value):
                raise InspectionStateInvalidError(
                    f"Respuesta inválida para «{item.question_text}»: {answer.value!r}")
        missing = [item.question_text for item in template.items
                   if item.required and item.id not in seen]
        if missing:
            raise InspectionStateInvalidError(
                "Faltan respuestas obligatorias: " + ", ".join(missing))

    def record_result(self, result: InspectionResultStatus, notes: str = "", *,
                      template: "InspectionChecklistTemplate | None" = None) -> None:
        if self.is_recorded():
            raise InspectionStateInvalidError("Esta inspección ya tiene un resultado registrado")
        if self.checklist_template_id is not None:
            if template is None:
                raise InspectionStateInvalidError(
                    "La inspección tiene plantilla: se requiere para validar las respuestas")
            self.validate_against(template)
        elif template is not None:
            raise InspectionStateInvalidError("La inspección no tiene plantilla asignada")
        self.result = result
        self.notes = notes
        self.executed_at = _utcnow()

    def fail(self, notes: str = "", *,
             template: "InspectionChecklistTemplate | None" = None) -> None:
        self.record_result(InspectionResultStatus.FAIL, notes, template=template)

    def passed(self) -> bool:
        return self.result in (InspectionResultStatus.PASS_,
                               InspectionResultStatus.PASS_WITH_OBSERVATIONS)
