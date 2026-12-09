"""Medidores de activos y sus lecturas (SDLC-ASSET-017, migración 499).

La lectura acumulada se guarda como texto Decimal y nunca baja (el dominio lo
impide y ``update`` sólo escribe si la fila conserva la lectura con que se
leyó: dos capturas simultáneas no se pisan).
"""

from __future__ import annotations

from decimal import Decimal

from backend.domain.assets.entities.asset_meter import AssetMeter
from backend.domain.assets.entities.asset_meter_reading import AssetMeterReading
from backend.domain.assets.enums import AssetMeterType
from backend.domain.assets.exceptions import AssetConcurrencyError, MeterReadingInvalidError
from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase

_METER_COLS = ("id", "asset_id", "meter_type", "unit_label", "current_reading",
               "created_at", "updated_at")


def _meter(row: dict) -> AssetMeter:
    return AssetMeter(id=row["id"], asset_id=row["asset_id"],
                      meter_type=AssetMeterType(row["meter_type"]),
                      unit_label=row["unit_label"],
                      current_reading=Decimal(row["current_reading"]),
                      created_at=row["created_at"], updated_at=row["updated_at"])


class SqliteAssetMeterRepository(AssetsRepositoryBase):
    def __init__(self, connection) -> None:
        super().__init__(connection)
        self._loaded: dict[str, str] = {}

    def _many(self, where: str, params: tuple) -> list[AssetMeter]:
        rows = self._query(f"SELECT {', '.join(_METER_COLS)} FROM asset_meters {where}"
                           " ORDER BY created_at", params)
        meters = [_meter(r) for r in rows]
        for meter in meters:
            self._loaded[meter.id] = str(meter.current_reading)
        return meters

    def save(self, meter: AssetMeter, *, operation_id: str) -> None:
        self._insert(
            "INSERT INTO asset_meters (id, asset_id, meter_type, unit_label, current_reading,"
            " operation_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (meter.id, meter.asset_id, meter.meter_type.value, meter.unit_label,
             str(meter.current_reading), operation_id, meter.created_at, meter.updated_at),
            MeterReadingInvalidError, "Medidor del activo")
        self._loaded[meter.id] = str(meter.current_reading)

    def update_reading(self, meter: AssetMeter) -> None:
        expected = self._loaded.get(meter.id)
        if expected is None:
            raise AssetConcurrencyError("El medidor no se leyó antes de actualizarlo")
        cursor = self._execute(
            "UPDATE asset_meters SET current_reading=?, updated_at=?"
            " WHERE id=? AND current_reading=?",
            (str(meter.current_reading), meter.updated_at, meter.id, expected))
        if cursor.rowcount == 0:
            raise AssetConcurrencyError("El medidor cambió desde que se leyó; recárgalo")
        self._loaded[meter.id] = str(meter.current_reading)

    def get(self, meter_id: str) -> AssetMeter | None:
        found = self._many("WHERE id=?", (meter_id,))
        return found[0] if found else None

    def list_for_asset(self, asset_id: str) -> list[AssetMeter]:
        return self._many("WHERE asset_id=?", (asset_id,))


class SqliteAssetMeterReadingRepository(AssetsRepositoryBase):
    _COLS = ("id", "meter_id", "asset_id", "reading_value", "recorded_by", "operation_id",
             "reading_at", "notes")

    def save(self, reading: AssetMeterReading) -> None:
        self._insert(
            f"INSERT INTO asset_meter_readings ({', '.join(self._COLS)})"
            f" VALUES ({', '.join('?' for _ in self._COLS)})",
            (reading.id, reading.meter_id, reading.asset_id, str(reading.reading_value),
             reading.recorded_by, reading.operation_id, reading.reading_at, reading.notes or ""),
            MeterReadingInvalidError, "Lectura del medidor")

    def list_for_meter(self, meter_id: str, *, limit: int = 100) -> list[AssetMeterReading]:
        rows = self._query(
            f"SELECT {', '.join(self._COLS)} FROM asset_meter_readings WHERE meter_id=?"
            " ORDER BY reading_at DESC, rowid DESC LIMIT ?", (meter_id, int(limit)))
        return [AssetMeterReading(**{**r, "reading_value": Decimal(r["reading_value"])})
                for r in rows]
