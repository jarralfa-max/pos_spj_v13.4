"""Revisión de una línea de precio (SDLC-PRICE-001).

Una lista aprobada o activa no admite cambios en sus filas: antes, para corregir
UN precio había que duplicar la lista completa. Una revisión es una versión
nueva de UNA línea (`product_price`) con su propia vigencia, motivo, autor,
aprobador y mínimo. La fila original no se reescribe: es el histórico.

Reglas de vigencia (puras, sin base de datos):

* Rige, en un día, la revisión vigente que empezó MÁS TARDE.
* Una revisión ACOTADA (con fin) nunca se interrumpe: cualquier otra que la
  traslape se rechaza, salvo que ella misma empiece después dentro de una
  revisión abierta (un precio temporal sobre un precio vigente).
* Una revisión ABIERTA (sin fin) queda sustituida por cualquiera que empiece
  después: es el cambio de precio normal y no se reescribe su fecha.
* Dos revisiones que empiezan el mismo día se rechazan (no habría cuál elegir).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from backend.domain.pricing.entities.product_price import _validity_day
from backend.domain.pricing.exceptions import InvalidPriceListError
from backend.domain.pricing.value_objects.money import Money
from backend.shared.ids import new_uuid


class PriceRevisionOverlapError(InvalidPriceListError):
    """La vigencia de la revisión traslapa otra de la misma línea."""


@dataclass
class PriceRevision:
    product_price_id: str
    price_list_id: str
    product_id: str
    sale_price: Money
    effective_from: str
    reason: str
    created_by_user_id: str
    approved_by_user_id: str
    operation_id: str
    id: str = field(default_factory=new_uuid)
    branch_id: str | None = None
    min_price: Money | None = None
    effective_to: str | None = None

    def __post_init__(self) -> None:
        if not self.product_price_id or not self.price_list_id or not self.product_id:
            raise InvalidPriceListError("La revisión requiere la línea de precio")
        if not isinstance(self.sale_price, Money):
            raise InvalidPriceListError("sale_price debe ser Money")
        if self.sale_price.amount <= 0:
            raise InvalidPriceListError("El precio de venta debe ser mayor a cero")
        if self.min_price is not None:
            if not isinstance(self.min_price, Money):
                raise InvalidPriceListError("min_price debe ser Money")
            if self.sale_price < self.min_price:
                raise InvalidPriceListError(
                    "El precio de venta no puede ser menor al mínimo de la revisión")
        self.reason = str(self.reason or "").strip()
        if not self.reason:
            raise InvalidPriceListError("El cambio de precio requiere un motivo")
        if not str(self.created_by_user_id or "").strip():
            raise InvalidPriceListError("El cambio de precio requiere autor")
        if not str(self.approved_by_user_id or "").strip():
            raise InvalidPriceListError("El cambio de precio requiere aprobador")
        desde = _validity_day(self.effective_from, "vigente desde")
        if desde is None:
            raise InvalidPriceListError("El cambio de precio requiere fecha de inicio")
        hasta = _validity_day(self.effective_to, "vigente hasta")
        if hasta is not None and hasta < desde:
            raise InvalidPriceListError("La vigencia no puede terminar antes de empezar")
        self.effective_from = desde.isoformat()
        self.effective_to = hasta.isoformat() if hasta else None

    @property
    def start(self) -> date:
        return date.fromisoformat(self.effective_from)

    @property
    def end(self) -> date | None:
        return date.fromisoformat(self.effective_to) if self.effective_to else None

    def covers(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day <= self.end)

    def overlaps(self, other: "PriceRevision") -> bool:
        fin_a = self.end or date.max
        fin_b = other.end or date.max
        return self.start <= fin_b and other.start <= fin_a


def ensure_no_conflict(new: PriceRevision, existing) -> None:
    """Rechaza la revisión si su vigencia choca con otra de la misma línea."""
    for actual in existing:
        if actual.product_price_id != new.product_price_id or actual.id == new.id:
            continue
        if actual.start == new.start:
            raise PriceRevisionOverlapError(
                f"Ya hay un cambio de precio que empieza el {actual.effective_from}")
        if not new.overlaps(actual):
            continue
        # La que empieza antes sólo puede ser sustituida si es abierta.
        primera = actual if actual.start < new.start else new
        if primera.end is not None:
            raise PriceRevisionOverlapError(
                "La vigencia traslapa el cambio de precio del "
                f"{actual.effective_from} al {actual.effective_to or 'sin fin'}")


def governing_revision(revisions, on_date) -> PriceRevision | None:
    """La revisión que rige en `on_date`: la vigente que empezó más tarde."""
    day = on_date if isinstance(on_date, date) else date.fromisoformat(str(on_date)[:10])
    vigentes = [r for r in revisions if r.covers(day)]
    return max(vigentes, key=lambda r: r.start) if vigentes else None
