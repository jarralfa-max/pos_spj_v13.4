"""AssetNumberFormat — formato del folio operativo del activo (§13, SDLC-ASSET-010).

El UUID es la identidad técnica; el folio (``ACT-000001``, ``ACT-QRO-000234``)
es la identidad operativa. El formato es configurable por sucursal (decisión
2026-11-02: lo configura el gerente): prefijo, dígitos del consecutivo y si
lleva el código de la sucursal. Nunca ``ACT-{uuid[:8]}``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.domain.assets.exceptions import AssetDomainError

_PREFIX_RE = re.compile(r"^[A-Z][A-Z0-9]{0,9}$")
MIN_DIGITS = 4
MAX_DIGITS = 10


@dataclass(frozen=True, slots=True)
class AssetNumberFormat:
    prefix: str = "ACT"
    digits: int = 6
    include_branch_code: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.prefix, str) or not _PREFIX_RE.match(self.prefix):
            raise AssetDomainError(
                "El prefijo del folio debe ser de 1 a 10 letras mayúsculas o dígitos, "
                "empezando con letra")
        if isinstance(self.digits, bool) or not isinstance(self.digits, int) \
                or not MIN_DIGITS <= self.digits <= MAX_DIGITS:
            raise AssetDomainError(
                f"Los dígitos del folio deben estar entre {MIN_DIGITS} y {MAX_DIGITS}")

    def render(self, series: str, number: int) -> str:
        """``series`` es la parte fija (``ACT`` o ``ACT-QRO``); ``number`` el consecutivo."""
        if number < 1:
            raise AssetDomainError("El consecutivo del folio empieza en 1")
        return f"{series}-{number:0{self.digits}d}"
