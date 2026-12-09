"""Casos de uso del registro de activos (§64, SDLC-ASSET-011).

Create / Update / Commission / Suspend / Reactivate / ChangeCondition. Todos
idempotentes por ``operation_id``, con ``require()`` en el backend, alcance de
datos, auditoría y evento canónico post-commit (ver ``base.py``).
"""

from __future__ import annotations

from datetime import date
from enum import Enum

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.result import AssetResult
from backend.application.assets.use_cases.base import (
    AssetCommandContext,
    AssetUseCaseBase,
    Outcome,
)
from backend.domain.assets.entities.asset import Asset
from backend.domain.assets.enums import (
    AssetCategoryStatus,
    AssetCondition,
    AssetCriticality,
    AssetOwnershipType,
    AssetStatus,
)
from backend.domain.assets.events import AssetEvents
from backend.domain.assets.exceptions import (
    AssetCategoryNotFoundError,
    AssetConcurrencyError,
    AssetDomainError,
    AssetLocationNotFoundError,
    AssetNotFoundError,
)

ENTITY_ASSET = "ASSET"

#: Campos que se capturan en el alta y se editan con ``ACTIVOS.editar``.
EDITABLE_FIELDS = frozenset({
    "name", "description", "manufacturer", "model", "notes", "criticality",
    "expected_useful_life_months", "current_location_id",
})
# El custodio y el empleado responsable sólo cambian por custodia (SDLC-ASSET-014).
#: Campos que identifican o dan origen al activo: además exigen ``ACTIVOS.editar.sensible``.
SENSITIVE_FIELDS = frozenset({
    "serial_number", "asset_category_id", "acquisition_date", "ownership_type",
    "supplier_id", "purchase_reference_id",
})
_ENUM_FIELDS = {"criticality": AssetCriticality, "ownership_type": AssetOwnershipType}


def _value(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, date):
        return value.isoformat()
    return value


def asset_snapshot(asset: Asset) -> dict:
    """Foto del activo para el antes/después de la auditoría (sin objetos)."""
    fields = ("asset_number", "name", "asset_category_id", "description", "manufacturer",
              "model", "serial_number", "acquisition_date", "current_branch_id",
              "current_location_id", "custodian_user_id", "responsible_employee_id",
              "supplier_id", "purchase_reference_id", "status", "condition", "criticality",
              "ownership_type", "expected_useful_life_months", "commissioned_at",
              "operational_start_date", "notes", "version")
    return {name: _value(getattr(asset, name)) for name in fields}


def _coerce(name: str, value):
    if value is None:
        return None
    if name in _ENUM_FIELDS and not isinstance(value, Enum):
        return _ENUM_FIELDS[name](value)
    if name == "acquisition_date" and isinstance(value, str):
        return date.fromisoformat(value) if value else None
    if name == "expected_useful_life_months" and value != "":
        return int(value)
    return value


def _load(uow, asset_id: str, expected_version: int | None = None) -> Asset:
    asset = uow.assets.get(asset_id)
    if asset is None:
        raise AssetNotFoundError(f"No existe el activo {asset_id}")
    if expected_version is not None and asset.version != int(expected_version):
        raise AssetConcurrencyError(
            f"El activo {asset.asset_number} cambió desde que se leyó; recárgalo")
    return asset


def _check_category(uow, category_id: str) -> None:
    category = uow.categories.get(category_id)
    if category is None or category.status is not AssetCategoryStatus.ACTIVE:
        raise AssetCategoryNotFoundError("La categoría no existe o está inactiva")


def _check_location(uow, location_id: str | None, branch_id: str | None) -> None:
    if not location_id:
        return
    location = uow.locations.get(location_id)
    if location is None or (location.branch_id and location.branch_id != branch_id):
        raise AssetLocationNotFoundError("La ubicación no existe en la sucursal del activo")


class CreateAssetUseCase(AssetUseCaseBase):
    operation_type = "ASSET_CREATE"

    def execute(self, ctx: AssetCommandContext, *, name: str, asset_category_id: str,
                branch_id: str, location_id: str | None = None, **fields):
        unknown = set(fields) - (EDITABLE_FIELDS | SENSITIVE_FIELDS) - {"condition"}
        if unknown:
            return AssetResult.fail(f"Campos no permitidos en el alta: {sorted(unknown)}",
                                    "INVALID", operation_id=ctx.operation_id)

        def apply(uow) -> Outcome:
            self._require_branch_scope(ctx, AssetPermissions.CREATE, branch_id)
            _check_category(uow, asset_category_id)
            _check_location(uow, location_id, branch_id)
            extra = {k: _coerce(k, v) for k, v in fields.items() if v not in (None, "")}
            extra.pop("current_location_id", None)
            if "condition" in extra and not isinstance(extra["condition"], AssetCondition):
                extra["condition"] = AssetCondition(extra["condition"])
            number = uow.asset_numbers.next_number(branch_id)
            asset = Asset.create(number, name, asset_category_id, ctx.operation_id,
                                 created_by_user_id=ctx.user_id, origin_branch_id=branch_id,
                                 current_location_id=location_id, **extra)
            uow.assets.save(asset)
            self._record(uow, ctx, entity_type=ENTITY_ASSET, entity_id=asset.id,
                         action="CREATE", event_name=AssetEvents.ASSET_REGISTERED, asset=asset,
                         after=asset_snapshot(asset))
            return Outcome(asset.id, f"Activo {number} registrado", {"asset_number": number})

        return self._run(ctx, AssetPermissions.CREATE, apply)


class UpdateAssetUseCase(AssetUseCaseBase):
    operation_type = "ASSET_UPDATE"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *,
                expected_version: int | None = None, **changes):
        unknown = set(changes) - EDITABLE_FIELDS - SENSITIVE_FIELDS
        if unknown:
            return AssetResult.fail(f"Campos no editables: {sorted(unknown)}", "INVALID",
                                    operation_id=ctx.operation_id)
        permissions = (AssetPermissions.EDIT,)
        if set(changes) & SENSITIVE_FIELDS:
            permissions += (AssetPermissions.EDIT_SENSITIVE,)

        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id, expected_version)
            self._require_asset_scope(ctx, AssetPermissions.EDIT, asset)
            before = asset_snapshot(asset)
            values = {k: _coerce(k, v) for k, v in changes.items()}
            if "name" in values and not str(values["name"] or "").strip():
                raise AssetDomainError("El nombre del activo es obligatorio")
            if "asset_category_id" in values:
                _check_category(uow, values["asset_category_id"])
            if "current_location_id" in values:
                location_id = values.pop("current_location_id")
                _check_location(uow, location_id, asset.current_branch_id)
                if location_id != asset.current_location_id:
                    asset.relocate(asset.current_branch_id, location_id)
            if "criticality" in values:
                asset.change_criticality(values.pop("criticality"))
            if values:
                if asset.status in (AssetStatus.DISPOSED, AssetStatus.SOLD, AssetStatus.DONATED,
                                    AssetStatus.STOLEN, AssetStatus.LOST):
                    raise AssetDomainError("No se edita un activo dado de baja")
                for name, value in values.items():
                    setattr(asset, name, value.strip() if isinstance(value, str) else value)
                asset._touch()
            after = asset_snapshot(asset)
            changed = sorted(k for k in after if after[k] != before[k] and k != "version")
            if not changed:
                raise AssetDomainError("No hay cambios que guardar")
            uow.assets.update(asset)
            self._record(uow, ctx, entity_type=ENTITY_ASSET, entity_id=asset.id,
                         action="UPDATE", event_name=AssetEvents.ASSET_UPDATED, asset=asset,
                         before=before, after=after, changed_fields=changed)
            return Outcome(asset.id, "Activo actualizado", {"changed_fields": changed})

        return self._run(ctx, permissions, apply)


class _StatusUseCase(AssetUseCaseBase):
    permission: str = ""
    action: str = ""
    event_name: str = AssetEvents.ASSET_STATUS_CHANGED
    message: str = ""

    def _mutate(self, asset: Asset, ctx: AssetCommandContext, **kwargs) -> None:
        raise NotImplementedError

    def execute(self, ctx: AssetCommandContext, asset_id: str, *,
                expected_version: int | None = None, **kwargs):
        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id, expected_version)
            self._require_asset_scope(ctx, self.permission, asset)
            before = asset_snapshot(asset)
            self._mutate(asset, ctx, **kwargs)
            uow.assets.update(asset)
            after = asset_snapshot(asset)
            self._record(uow, ctx, entity_type=ENTITY_ASSET, entity_id=asset.id,
                         action=self.action, event_name=self.event_name, asset=asset,
                         before=before, after=after, previous_status=before["status"],
                         new_status=after["status"], previous_condition=before["condition"],
                         new_condition=after["condition"])
            return Outcome(asset.id, self.message, {"status": after["status"]})

        return self._run(ctx, self.permission, apply)


class CommissionAssetUseCase(_StatusUseCase):
    operation_type = "ASSET_COMMISSION"
    permission = AssetPermissions.COMMISSION
    action = "COMMISSION"
    event_name = AssetEvents.ASSET_COMMISSIONED
    message = "Activo puesto en operación"

    def _mutate(self, asset, ctx, operational_start_date: date | None = None) -> None:
        asset.commission(operational_start_date=operational_start_date)


class SuspendAssetUseCase(_StatusUseCase):
    operation_type = "ASSET_SUSPEND"
    permission = AssetPermissions.SUSPEND
    action = "SUSPEND"
    message = "Activo fuera de servicio"

    def _mutate(self, asset, ctx) -> None:
        if not ctx.reason.strip():
            raise AssetDomainError("Suspender un activo requiere motivo")
        asset.suspend(ctx.reason.strip())


class ReactivateAssetUseCase(_StatusUseCase):
    operation_type = "ASSET_REACTIVATE"
    permission = AssetPermissions.REACTIVATE
    action = "REACTIVATE"
    message = "Activo reactivado"

    def _mutate(self, asset, ctx) -> None:
        asset.reactivate()


class ChangeAssetConditionUseCase(_StatusUseCase):
    operation_type = "ASSET_CHANGE_CONDITION"
    permission = AssetPermissions.CHANGE_CONDITION
    action = "CHANGE_CONDITION"
    event_name = AssetEvents.ASSET_CONDITION_CHANGED
    message = "Condición actualizada"

    def _mutate(self, asset, ctx, condition=None) -> None:
        try:
            new_condition = condition if isinstance(condition, AssetCondition) \
                else AssetCondition(condition)
        except ValueError as exc:
            raise AssetDomainError(f"Condición inválida: {condition!r}") from exc
        if new_condition is asset.condition:
            raise AssetDomainError("El activo ya tiene esa condición")
        asset.change_condition(new_condition)
