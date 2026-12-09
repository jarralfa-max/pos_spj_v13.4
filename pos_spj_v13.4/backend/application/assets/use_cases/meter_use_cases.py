"""Medidores de activos y captura de lecturas (§39, SDLC-ASSET-017).

Registrar un medidor es configurar el mantenimiento del activo (permiso de
crear plan); capturar una lectura es trabajo de quien opera o atiende el
equipo (permiso de iniciar órdenes de trabajo — no existe un permiso propio de
medidores en el catálogo de §75). La lectura acumulada nunca baja y cada
captura deja historial, auditoría y ``ASSET_METER_READING_RECORDED``. La OT por
umbral la genera el ciclo de fondo (``maintenance_scheduler``), no la captura.
"""

from __future__ import annotations

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.use_cases.base import (
    AssetCommandContext,
    AssetUseCaseBase,
    Outcome,
)
from backend.application.assets.use_cases.registry_use_cases import _load
from backend.domain.assets.entities.asset_meter import AssetMeter
from backend.domain.assets.entities.asset_meter_reading import AssetMeterReading
from backend.domain.assets.entities.maintenance_execution import to_decimal
from backend.domain.assets.enums import AssetMeterType
from backend.domain.assets.events import AssetEvents
from backend.domain.assets.exceptions import AssetDomainError, AssetMeterNotFoundError

ENTITY_METER = "METER"


class RegisterAssetMeterUseCase(AssetUseCaseBase):
    operation_type = "ASSET_METER_REGISTER"

    def execute(self, ctx: AssetCommandContext, asset_id: str, *, meter_type: str,
                unit_label: str, initial_reading="0"):
        permission = AssetPermissions.MAINTENANCE_PLAN_CREATE

        def apply(uow) -> Outcome:
            asset = _load(uow, asset_id)
            self._require_asset_scope(ctx, permission, asset)
            try:
                kind = AssetMeterType(meter_type)
            except ValueError as exc:
                raise AssetDomainError(f"Tipo de medidor inválido: {meter_type!r}") from exc
            meter = AssetMeter.create(asset.id, kind, unit_label)
            meter.current_reading = to_decimal(initial_reading, "Lectura inicial")
            uow.meters.save(meter, operation_id=ctx.operation_id)
            self._record(uow, ctx, entity_type=ENTITY_METER, entity_id=meter.id,
                         action="METER_REGISTER", event_name=AssetEvents.ASSET_METER_REGISTERED,
                         asset=asset, after={"meter_type": kind.value, "unit": meter.unit_label,
                                             "reading": str(meter.current_reading)},
                         meter_id=meter.id, meter_type=kind.value)
            return Outcome(meter.id, f"Medidor registrado en {asset.asset_number}",
                           {"asset_id": asset.id})

        return self._run(ctx, permission, apply)


class RecordMeterReadingUseCase(AssetUseCaseBase):
    operation_type = "ASSET_METER_READING"

    def execute(self, ctx: AssetCommandContext, meter_id: str, *, reading, notes: str = ""):
        permission = AssetPermissions.WORK_ORDER_START

        def apply(uow) -> Outcome:
            meter = uow.meters.get(meter_id)
            if meter is None:
                raise AssetMeterNotFoundError(f"No existe el medidor {meter_id}")
            asset = _load(uow, meter.asset_id)
            self._require_asset_scope(ctx, permission, asset)
            value = to_decimal(reading, "Lectura")
            before = str(meter.current_reading)
            meter.advance_to(value)                 # nunca baja (§39)
            uow.meters.update_reading(meter)
            entry = AssetMeterReading.create(meter.id, asset.id, value, ctx.user_id,
                                             ctx.operation_id, notes=notes or "")
            uow.meter_readings.save(entry)
            self._record(uow, ctx, entity_type=ENTITY_METER, entity_id=meter.id,
                         action="METER_READING", event_name=AssetEvents.ASSET_METER_READING_RECORDED,
                         asset=asset, before={"reading": before},
                         after={"reading": str(meter.current_reading)}, meter_id=meter.id,
                         reading=str(value), unit=meter.unit_label)
            return Outcome(entry.id, f"Lectura {value} {meter.unit_label} registrada",
                           {"meter_id": meter.id, "reading": str(value)})

        return self._run(ctx, permission, apply)
