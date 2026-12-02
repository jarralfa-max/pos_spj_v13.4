"""Lectura estructurada de un código de permiso (SDLC-ARQ-PERM-005).

El permiso sigue siendo la cadena ``MODULO.accion`` que guarda `rol_permisos`
y que exigen las políticas con `require()`: este módulo NO cambia la identidad
de ningún permiso ni cómo se concede. Lo que añade es una LECTURA de esa cadena
en las cinco dimensiones que pide `docs/sdlc/inputs/requisitos-arquitectura.md`
§3 — módulo, acción, recurso, ámbito y condiciones — para que la UI de
administración y las auditorías no tengan que adivinar qué significa
``CAJA.ver.todas_sucursales``.

Reglas de lectura (deliberadamente simples y reversibles):

* El ámbito va codificado como ÚLTIMO segmento de la acción
  (``ver.sucursal_propia``, ``ver.todas_sucursales``, ``ver.propia``). Sólo se
  reconoce el vocabulario de `SCOPE_SUFFIXES`; cualquier otro segmento es parte
  de la acción o del recurso. ``CONFIGURACION.sucursal.ver`` NO tiene ámbito:
  ahí ``sucursal`` es el recurso.
* Tras quitar el ámbito, el último segmento es la acción y lo anterior el
  recurso (``CRM.leads.ver.propia`` → recurso ``leads``, acción ``ver``,
  ámbito ``OWN``). Un código sin recurso tiene ``resource=None``.
* Si el ámbito es el ÚNICO segmento (``INTELIGENCIA_BI.busqueda_global``), la
  acción conserva ese segmento y el ámbito se reporta igual.
* Las condiciones no se leen del nombre: las declara quien conoce la regla (el
  catálogo, `permission_catalog.PERMISSION_CONDITIONS`) y se adjuntan aquí.

Puro: sin base de datos ni otras capas, igual que `codes.py`.
"""
from __future__ import annotations

from dataclasses import dataclass

from backend.security.permissions.codes import (
    SEPARATOR,
    normalize_permission,
    permission_code,
    split_permission,
)

#: Ámbitos reconocidos. Son los que hoy van codificados en los nombres.
OWN = "OWN"                          # registros propios del usuario
BRANCH = "BRANCH"                    # la sucursal propia / activa
ASSIGNED_BRANCHES = "ASSIGNED_BRANCHES"
ALL_BRANCHES = "ALL_BRANCHES"
COMPANY = "COMPANY"
GLOBAL = "GLOBAL"                    # búsqueda sin filtro de sucursal

#: Sufijo de acción → ámbito. Evidencia: los `permissions.py` de cada contexto
#: (Caja, Inventario, Compras, Mermas, Producción, Pedidos, RRHH, Transferencias,
#: Clientes, CRM, Cotizaciones, Activos, BI).
SCOPE_SUFFIXES: dict[str, str] = {
    "propia": OWN,
    "propios": OWN,
    "sucursal": BRANCH,
    "sucursal_propia": BRANCH,
    "sucursales_asignadas": ASSIGNED_BRANCHES,
    "todas_sucursales": ALL_BRANCHES,
    "todas": ALL_BRANCHES,
    "empresa": COMPANY,
    "global": GLOBAL,
    "busqueda_global": GLOBAL,
}


@dataclass(frozen=True)
class PermissionCondition:
    """Condición que acota un permiso fuera de su nombre.

    ``kind`` dice qué tipo de regla es (p. ej. ``monetary_limit``) y ``source``
    dónde vive su valor vigente (tabla o parámetro gobernado). El permiso se
    concede igual; la condición decide en cada operación si alcanza.
    """
    kind: str
    source: str
    description: str = ""


@dataclass(frozen=True)
class PermissionDescriptor:
    code: str
    module: str
    action: str
    resource: str | None = None
    scope: str | None = None
    conditions: tuple[PermissionCondition, ...] = ()

    @property
    def normalized(self) -> str:
        """Forma de comparación (la misma que usa `is_granted`)."""
        return normalize_permission(self.code)


def describe_permission(code: str,
                        conditions: tuple[PermissionCondition, ...] = ()) -> PermissionDescriptor:
    """Descompone ``MODULO.accion`` sin perder el código original.

    ``code`` se devuelve en su forma de almacenamiento (`permission_code`), así
    que el descriptor es compatible con lo que guarda `rol_permisos`.
    """
    module, raw_action = split_permission(code)
    if not module:
        raise ValueError(f"Código de permiso sin módulo: {code!r}")
    segments = [s for s in raw_action.split(SEPARATOR) if s]
    scope = SCOPE_SUFFIXES.get(segments[-1]) if segments else None
    if scope is not None and len(segments) > 1:
        segments = segments[:-1]
    action = segments[-1] if segments else raw_action
    resource = SEPARATOR.join(segments[:-1]) or None
    return PermissionDescriptor(
        code=permission_code(module, raw_action),
        module=module,
        action=action,
        resource=resource,
        scope=scope,
        conditions=tuple(conditions),
    )


__all__ = [
    "ALL_BRANCHES", "ASSIGNED_BRANCHES", "BRANCH", "COMPANY", "GLOBAL", "OWN",
    "PermissionCondition", "PermissionDescriptor", "SCOPE_SUFFIXES",
    "describe_permission",
]
