"""Sesión sin sucursal para perfiles transversales (SDLC-ARQ-SCOPE-001).

Decisión del responsable (2026-12-01):

* Sólo la abren usuarios con alcance corporativo o transversal (logística,
  compras, finanzas corporativas, gerencia general, administración) y sólo en
  estaciones LOGISTICS, BACK_OFFICE o ADMIN; nunca en POS.
* Módulos: Logística, Transferencias, Pedidos y repartos, Compras, consultas de
  Inventario, Reportes/BI, Finanzas corporativas y, para administradores,
  Configuración. Nunca Caja ni Punto de Venta.
* No cambia el anclaje de la estación (re-anclar sigue SDLC-ARQ-TERM-002).
* Cada operación transversal declara origen y destino explícitos; si necesita
  sucursal, el sistema la pide: nunca la toma por defecto.

Selector de la pantalla de inicio de sesión (respuesta del 2026-12-01, fase C):
«transversal» = alcance de toda la empresa o de más de un sitio;
``DELIVERY_COORDINATION`` cuenta como LOGISTICS. El selector «Sucursal» sólo
aparece a un usuario transversal en una estación LOGISTICS, BACK_OFFICE o ADMIN;
opciones = sus sucursales + «Todas (sin sucursal)»; valor inicial = la sucursal
anclada a la estación (si no la alcanza o no hay ancla, ninguno: se elige). La
sesión sin sucursal se elige a propósito, nunca por omisión.

Puro: sin dependencias de infraestructura.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

#: Tipos de estación donde puede abrirse (vocabulario del enrolamiento).
BRANCHLESS_WORKSTATION_TYPES = frozenset({"LOGISTICS", "BACK_OFFICE", "ADMIN"})

#: Vocabulario local de `workstations` (Configuración → Estaciones) → enrolamiento.
_WORKSTATION_ALIASES = {
    "BACKOFFICE": "BACK_OFFICE",
    "ADMINISTRATION": "ADMIN",
    "DELIVERY_COORDINATION": "LOGISTICS",
}

#: Módulos del shell que se ofrecen en una sesión sin sucursal.
BRANCHLESS_MODULES = frozenset({
    "logistics", "transfers", "orders_delivery", "purchasing", "inventory",
    "business_intelligence", "finance",
})
#: Sólo para administradores.
BRANCHLESS_ADMIN_MODULES = frozenset({"configuracion"})
#: Nunca sin sucursal (explícito: Caja y Punto de Venta).
NEVER_BRANCHLESS_MODULES = frozenset({"sales_pos", "cash_register"})


#: Etiqueta de la opción sin sucursal del selector.
ALL_BRANCHES_LABEL = "Todas (sin sucursal)"


@dataclass(frozen=True)
class SessionBranchOption:
    """Una opción del selector «Sucursal». ``branch_id == ""`` = sin sucursal."""
    branch_id: str
    label: str

    @property
    def branchless(self) -> bool:
        return self.branch_id == ""


@dataclass(frozen=True)
class SessionBranchChoice:
    """Qué muestra el inicio de sesión. ``initial_branch_id=None``: nada
    preseleccionado (el usuario tiene que elegir)."""
    visible: bool
    options: tuple[SessionBranchOption, ...] = ()
    initial_branch_id: str | None = None


HIDDEN_CHOICE = SessionBranchChoice(visible=False)


def is_transversal(*, company_wide: bool, site_ids: Iterable[str]) -> bool:
    """Alcance de toda la empresa o de más de un sitio."""
    return bool(company_wide) or len({str(s) for s in site_ids if s}) > 1


def session_branch_choice(*, workstation_type: str | None, transversal: bool,
                          branches: Iterable[tuple[str, str]],
                          anchor_branch_id: str | None) -> SessionBranchChoice:
    """El selector sólo existe donde puede abrirse una sesión sin sucursal."""
    if not branchless_session_allowed(workstation_type, transversal=transversal):
        return HIDDEN_CHOICE
    vistas: dict[str, str] = {}
    for branch_id, nombre in branches:
        clave = str(branch_id or "").strip()
        if clave and clave not in vistas:
            vistas[clave] = str(nombre or "").strip() or clave
    opciones = tuple(SessionBranchOption(i, n) for i, n in
                     sorted(vistas.items(), key=lambda par: (par[1].casefold(), par[0])))
    ancla = str(anchor_branch_id or "").strip()
    return SessionBranchChoice(
        visible=True,
        options=opciones + (SessionBranchOption("", ALL_BRANCHES_LABEL),),
        initial_branch_id=ancla if ancla in vistas else None)


class BranchRequiredError(ValueError):
    """La operación necesita una sucursal y no se indicó: se pide, no se adivina."""


def normalize_workstation_type(value: str | None) -> str:
    tipo = str(value or "").strip().upper()
    return _WORKSTATION_ALIASES.get(tipo, tipo)


def branchless_session_allowed(workstation_type: str | None, *, transversal: bool) -> bool:
    return bool(transversal) and \
        normalize_workstation_type(workstation_type) in BRANCHLESS_WORKSTATION_TYPES


def session_branch_switch_allowed(workstation_type: str | None) -> bool:
    """«Cambiar sucursal» de la sesión abierta (SDLC-UI-016).

    Decisión del responsable (2026-12-08): se acepta sin
    ``APPLICATION_CONTEXT_SWITCH`` con la condición de esta regla: sólo se ofrece
    en estaciones LOGISTICS, BACK_OFFICE o ADMIN (mismo vocabulario y
    equivalencias que la sesión sin sucursal). Una estación POS sigue anclada a su
    sucursal; un tipo desconocido o vacío también se rechaza (falla cerrado).
    """
    return normalize_workstation_type(workstation_type) in BRANCHLESS_WORKSTATION_TYPES


def module_allowed_without_branch(module_id: str, *, is_admin: bool) -> bool:
    modulo = str(module_id or "")
    if not modulo:          # inicio/ayuda del shell: no son módulos operativos
        return True
    if modulo in NEVER_BRANCHLESS_MODULES:
        return False
    if modulo in BRANCHLESS_MODULES:
        return True
    return bool(is_admin) and modulo in BRANCHLESS_ADMIN_MODULES


def require_explicit_branch(branch_id: str | None, *, role: str) -> str:
    """`role` = «origen», «destino», «sucursal»… para el mensaje."""
    valor = str(branch_id or "").strip()
    if not valor:
        raise BranchRequiredError(f"Indica la sucursal de {role}: no se toma una por defecto")
    return valor


__all__ = [
    "ALL_BRANCHES_LABEL", "BRANCHLESS_ADMIN_MODULES", "BRANCHLESS_MODULES",
    "BRANCHLESS_WORKSTATION_TYPES", "BranchRequiredError", "HIDDEN_CHOICE",
    "NEVER_BRANCHLESS_MODULES", "SessionBranchChoice", "SessionBranchOption",
    "branchless_session_allowed", "is_transversal", "module_allowed_without_branch",
    "normalize_workstation_type", "require_explicit_branch", "session_branch_choice",
    "session_branch_switch_allowed",
]
