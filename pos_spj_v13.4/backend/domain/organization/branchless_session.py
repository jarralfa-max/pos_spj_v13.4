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

Puro: sin dependencias de infraestructura.
"""

from __future__ import annotations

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


class BranchRequiredError(ValueError):
    """La operación necesita una sucursal y no se indicó: se pide, no se adivina."""


def normalize_workstation_type(value: str | None) -> str:
    tipo = str(value or "").strip().upper()
    return _WORKSTATION_ALIASES.get(tipo, tipo)


def branchless_session_allowed(workstation_type: str | None, *, transversal: bool) -> bool:
    return bool(transversal) and \
        normalize_workstation_type(workstation_type) in BRANCHLESS_WORKSTATION_TYPES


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
    "BRANCHLESS_ADMIN_MODULES", "BRANCHLESS_MODULES", "BRANCHLESS_WORKSTATION_TYPES",
    "BranchRequiredError", "NEVER_BRANCHLESS_MODULES", "branchless_session_allowed",
    "module_allowed_without_branch", "normalize_workstation_type", "require_explicit_branch",
]
