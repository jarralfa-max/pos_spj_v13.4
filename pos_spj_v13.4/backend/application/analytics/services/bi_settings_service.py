"""BiSettingsService — parámetros configurables del dashboard BI.

Umbrales de alertas, metas y parámetros de forecast. Persiste vía un `store`
con contrato get(key, default)/set(key, value). Sin SQL ni DDL aquí (REGLA:
sólo migrations toca schema). Los valores por defecto viven aquí, no
hardcodeados en la UI.

SDLC-BI-002: los parámetros `bi.*` son parámetros GOBERNADOS de Configuración
(catálogo `backend/application/settings/catalog.py`, sincronizado por la
migración 419). `for_connection()` los lee con `ConfigurationReader` y
`UpdateBiSettingsUseCase` los cambia con `GovernedSettingsWriter` (versión +
auditoría), igual que Cárnico o Productos. Antes nadie pasaba almacén y todo
caía a `_MemoryStore`: los umbrales eran fijos en la práctica.
"""
from __future__ import annotations

from typing import Callable, Mapping

_PREFIX = "bi."

#: Permiso para cambiar los parámetros de BI (mismo código que la sección
#: "configuracion" de `BiDashboardService.SECTION_PERMISSION`).
CONFIGURE_PERMISSION = "INTELIGENCIA_BI.configurar"

# clave lógica → (clave de settings, valor por defecto, tipo)
_DEFAULTS = {
    "threshold_merma_pct": (f"{_PREFIX}threshold_merma_pct", 3.0, float),
    "threshold_margen_bajo_pct": (f"{_PREFIX}threshold_margen_bajo_pct", 10.0, float),
    "threshold_caida_ventas_pct": (f"{_PREFIX}threshold_caida_ventas_pct", 20.0, float),
    "threshold_cxc_aumento_pct": (f"{_PREFIX}threshold_cxc_aumento_pct", 25.0, float),
    "threshold_compras_aumento_pct": (f"{_PREFIX}threshold_compras_aumento_pct", 30.0, float),
    "forecast_window_days": (f"{_PREFIX}forecast_window_days", 30, int),
    "meta_ventas_periodo": (f"{_PREFIX}meta_ventas_periodo", 0.0, float),
}


class _MemoryStore:
    """Store en memoria (fallback para pruebas o cuando no hay ConfigService)."""

    def __init__(self):
        self._d: dict = {}

    def get(self, key, default_value=None):
        return self._d.get(key, default_value)

    def set(self, key, value):
        self._d[key] = value


class _GovernedStore:
    """Lee los `bi.*` gobernados. No escribe: cambiar un parámetro exige actor
    y permiso, así que pasa por `UpdateBiSettingsUseCase`."""

    def __init__(self, connection) -> None:
        from backend.application.settings.configuration_reader import ConfigurationReader

        self._reader = ConfigurationReader(connection)

    def get(self, key, default_value=None):
        return self._reader.get(key)

    def set(self, key, value):
        raise PermissionError(
            "Los parámetros de BI se cambian con UpdateBiSettingsUseCase (actor y permiso).")


class BiSettingsService:
    def __init__(self, store=None):
        self._store = store or _MemoryStore()

    @classmethod
    def for_connection(cls, connection) -> "BiSettingsService":
        """Los parámetros persistidos de esta base (SDLC-BI-002)."""
        return cls(_GovernedStore(connection))

    def get(self, logical_key: str):
        setting_key, default, caster = _DEFAULTS[logical_key]
        raw = self._store.get(setting_key, default)
        try:
            return caster(raw)
        except (TypeError, ValueError):
            return default

    def set(self, logical_key: str, value) -> None:
        setting_key, default, caster = _DEFAULTS[logical_key]
        try:
            value = caster(value)
        except (TypeError, ValueError):
            value = default
        self._store.set(setting_key, value)

    def all(self) -> dict:
        return {k: self.get(k) for k in _DEFAULTS}

    @property
    def defaults(self) -> dict:
        return {k: v[1] for k, v in _DEFAULTS.items()}


def setting_key(logical_key: str) -> str:
    return _DEFAULTS[logical_key][0]


class UpdateBiSettingsUseCase:
    """Cambia parámetros de BI con versión y auditoría (`GovernedSettingsWriter`)."""

    def __init__(self, can: Callable[[str], bool]) -> None:
        self._can = can

    def execute(self, connection, *, actor_user_id: str,
                changes: Mapping[str, object]) -> tuple[bool, str]:
        from backend.application.settings.governance import GovernedSettingsWriter
        from backend.domain.settings.exceptions import ConfigurationDomainError
        from backend.shared.ids import new_uuid

        if not actor_user_id:
            return False, "Se requiere un usuario autenticado."
        if not self._can(CONFIGURE_PERMISSION):
            return False, f"Sin permiso {CONFIGURE_PERMISSION}."
        unknown = sorted(set(changes) - set(_DEFAULTS))
        if unknown:
            return False, f"Parámetros desconocidos: {', '.join(unknown)}"
        writer = GovernedSettingsWriter(connection)
        try:
            writer.stage({setting_key(k): v for k, v in changes.items()},
                         actor_user_id=actor_user_id, operation_id=new_uuid(),
                         reason="Inteligencia de Negocios → Configuración")
            connection.commit()
        except ConfigurationDomainError as exc:
            connection.rollback()
            return False, str(exc)
        writer.publish()
        return True, "Parámetros de BI guardados"
