"""Tarifas del procesador de pagos por medio de cobro y plazo (SDLC-PAY-018, fase C).

Respuesta del responsable (2026-12-01):

* Una tarifa por MEDIO DE COBRO (Point, enlace de pago, QR) y PLAZO DE LIBERACIÓN
  del dinero (al momento = 0 días, o N días). Los porcentajes los captura el
  responsable en Parámetros (`payments.processor_fee_tariffs`); aquí no hay
  ningún valor de tarifa por omisión.
* La tarifa sólo ESTIMA: cada liquidación registra la comisión REAL del reporte
  del procesador, y la diferencia contra lo estimado va en su propio asiento.

Forma guardada (parámetro JSON, un objeto)::

    {"POINT": {"0": {"percent": "3.49", "fixed": "0", "vat_percent": "16"},
               "14": {"percent": "2.89"}},
     "PAYMENT_LINK": {"0": {"percent": "3.79"}},
     "QR": {"0": {"percent": "3.49"}}}

`fixed` (por liquidación) y `vat_percent` son opcionales (0 y 16). Los importes
viajan como texto o número entero; un `float` se rechaza (dinero en Decimal).

Puro: sin dependencias de infraestructura.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from typing import Any, Mapping

_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")
#: IVA de la comisión cuando la tarifa no lo indica (tasa general vigente, la
#: misma que ya usaba `payments.processor_fee_vat_percent`).
DEFAULT_FEE_VAT_PERCENT = Decimal("16")


class CollectionMethod(str, Enum):
    """Medio de cobro del procesador."""
    POINT = "POINT"
    PAYMENT_LINK = "PAYMENT_LINK"
    QR = "QR"


class ProcessorTariffError(ValueError):
    """La tabla de tarifas guardada no tiene la forma esperada."""


def _decimal(valor: Any, donde: str) -> Decimal:
    if isinstance(valor, bool) or isinstance(valor, float):
        raise ProcessorTariffError(f"{donde}: use texto o entero, no {type(valor).__name__}")
    try:
        numero = Decimal(str(valor).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ProcessorTariffError(f"{donde}: {valor!r} no es un número") from exc
    if not numero.is_finite() or numero < 0:
        raise ProcessorTariffError(f"{donde}: debe ser un número ≥ 0")
    return numero


@dataclass(frozen=True)
class ProcessorFeeTariff:
    """Porcentaje sobre el bruto + fijo por liquidación + IVA de la comisión."""
    percent: Decimal
    fixed: Decimal = Decimal("0")
    vat_percent: Decimal = DEFAULT_FEE_VAT_PERCENT

    def __post_init__(self) -> None:
        if self.percent < 0 or self.percent > _HUNDRED or self.fixed < 0 \
                or self.vat_percent < 0 or self.vat_percent > _HUNDRED:
            raise ProcessorTariffError("Tarifa fuera de rango")

    @property
    def configured(self) -> bool:
        return self.percent > 0 or self.fixed > 0

    def fee_for(self, gross: Decimal) -> Decimal:
        return (gross * self.percent / _HUNDRED + self.fixed).quantize(
            _CENT, rounding=ROUND_HALF_UP)

    def vat_for(self, fee: Decimal) -> Decimal:
        return (fee * self.vat_percent / _HUNDRED).quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class TariffKey:
    method: CollectionMethod
    release_days: int


def parse_tariff_table(value: Mapping[str, Any] | None) -> dict[TariffKey, ProcessorFeeTariff]:
    """Valida y convierte el parámetro guardado. Vacío = sin tarifas."""
    if not value:
        return {}
    if not isinstance(value, Mapping):
        raise ProcessorTariffError("La tabla de tarifas debe ser un objeto")
    tabla: dict[TariffKey, ProcessorFeeTariff] = {}
    for medio_txt, plazos in value.items():
        try:
            medio = CollectionMethod(str(medio_txt).strip().upper())
        except ValueError as exc:
            raise ProcessorTariffError(
                f"Medio de cobro desconocido: {medio_txt!r} (POINT, PAYMENT_LINK o QR)") from exc
        if not isinstance(plazos, Mapping):
            raise ProcessorTariffError(f"{medio.value}: los plazos deben ser un objeto")
        for dias_txt, datos in plazos.items():
            dias_txt = str(dias_txt).strip()
            if not dias_txt.isdigit():
                raise ProcessorTariffError(
                    f"{medio.value}: el plazo {dias_txt!r} debe ser un número de días (0 = al momento)")
            if not isinstance(datos, Mapping) or "percent" not in datos:
                raise ProcessorTariffError(f"{medio.value}/{dias_txt}: falta «percent»")
            donde = f"{medio.value}/{dias_txt}"
            tabla[TariffKey(medio, int(dias_txt))] = ProcessorFeeTariff(
                percent=_decimal(datos["percent"], f"{donde}.percent"),
                fixed=_decimal(datos.get("fixed", "0"), f"{donde}.fixed"),
                vat_percent=_decimal(datos.get("vat_percent", DEFAULT_FEE_VAT_PERCENT),
                                     f"{donde}.vat_percent"))
    return tabla


def tariff_for(table: Mapping[TariffKey, ProcessorFeeTariff], method: str | None,
               release_days: int | None) -> ProcessorFeeTariff | None:
    """La tarifa exacta de ese medio y plazo, o None (no se aproxima con otra)."""
    if not method or release_days is None:
        return None
    try:
        clave = TariffKey(CollectionMethod(str(method).strip().upper()), int(release_days))
    except (ValueError, TypeError):
        return None
    tarifa = table.get(clave)
    return tarifa if tarifa is not None and tarifa.configured else None


__all__ = [
    "DEFAULT_FEE_VAT_PERCENT", "CollectionMethod", "ProcessorFeeTariff",
    "ProcessorTariffError", "TariffKey", "parse_tariff_table", "tariff_for",
]
