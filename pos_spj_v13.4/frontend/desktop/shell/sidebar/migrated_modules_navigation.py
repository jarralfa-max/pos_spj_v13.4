"""Real `NavigationItemDefinition`s for the SHELL-16-migrated modules —
SHELL-16½ (new-shell live-wiring prerequisite, piece 3 of 4).

Every existing `NavigationItemDefinition` construction anywhere in the
repo, before this file, was a fictional 1-item test fixture (`item_id=
"nav.sales.pos"`, `module_id="sales"`, ids that don't match any real
module). None of the 9 migrated modules' `shell_registration.py` files
populate `ModuleDescriptor.navigation_items` either — `GlobalSidebar` has
never had anything real to render for them. This file is that: one
`NavigationItemDefinition` per migrated module, built from each module's
own real, already-existing `MODULE_ID`/`ROUTE_ID`/`..._REQUIRED_PERMISSION`
constants (never re-typed by hand — a typo here would silently produce a
sidebar item that resolves to nothing, since `SidebarResolver` drops
unregistered `route_id`/`module_id` items rather than erroring).

Labels match `interfaz/menu_lateral.py`'s existing Spanish button text
verbatim (minus the emoji prefix — new-shell icons are semantic
identifiers, not emoji; see `test_no_emoji_icons_in_new_frontend`), so a
user moving from the legacy menu to this one sees the same names. `order`
follows the same top-to-bottom sequence `menu_lateral.py` already uses for
these 9 buttons. (SDLC-UI-012 replaced that sequence with the approved
grouped order below.)

Not itself wired into `NavigationItemRegistry` here — `register_migrated_
modules_navigation()` is a small helper for whatever composes the real
shell (main.py's eventual replacement) to call once, matching how
`ModuleRegistry`/`RouteRegistry` are populated by that same caller, not by
this module importing and mutating a registry at import time.
"""
from __future__ import annotations

from frontend.desktop.components.icons import Icons
from frontend.desktop.modules.assets.shell_registration import (
    ASSETS_MODULE_ID,
    ASSETS_REQUIRED_PERMISSION,
    ASSETS_ROUTE_ID,
)
from frontend.desktop.modules.pricing.shell_registration import (
    PRICING_MODULE_ID,
    PRICING_REQUIRED_PERMISSION,
    PRICING_ROUTE_ID,
)
from frontend.desktop.modules.business_intelligence.shell_registration import (
    BUSINESS_INTELLIGENCE_MODULE_ID,
    BUSINESS_INTELLIGENCE_REQUIRED_PERMISSION,
    BUSINESS_INTELLIGENCE_ROUTE_ID,
)
from frontend.desktop.modules.logistics.shell_registration import (
    LOGISTICS_MODULE_ID,
    LOGISTICS_REQUIRED_PERMISSION,
    LOGISTICS_ROUTE_ID,
)
from frontend.desktop.modules.losses.shell_registration import (
    LOSSES_MODULE_ID,
    LOSSES_REQUIRED_PERMISSION,
    LOSSES_ROUTE_ID,
)
from frontend.desktop.modules.meat_processing.shell_registration import (
    MEAT_PROCESSING_MODULE_ID,
    MEAT_PROCESSING_REQUIRED_PERMISSION,
    MEAT_PROCESSING_ROUTE_ID,
)
from frontend.desktop.modules.orders_delivery.shell_registration import (
    ORDERS_DELIVERY_MODULE_ID,
    ORDERS_DELIVERY_REQUIRED_PERMISSION,
    ORDERS_DELIVERY_ROUTE_ID,
)
from frontend.desktop.modules.fidelidad.shell_registration import (
    FIDELIDAD_MODULE_ID,
    FIDELIDAD_REQUIRED_PERMISSION,
    FIDELIDAD_ROUTE_ID,
)
from frontend.desktop.modules.cash_register.shell_registration import (
    CASH_REGISTER_MODULE_ID,
    CASH_REGISTER_REQUIRED_PERMISSION,
    CASH_REGISTER_ROUTE_ID,
)
from frontend.desktop.modules.configuracion.shell_registration import (
    CONFIGURACION_MODULE_ID,
    CONFIGURACION_REQUIRED_PERMISSION,
    CONFIGURACION_ROUTE_ID,
)
from frontend.desktop.modules.customers_crm.shell_registration import (
    CUSTOMERS_CRM_MODULE_ID,
    CUSTOMERS_CRM_REQUIRED_PERMISSION,
    CUSTOMERS_CRM_ROUTE_ID,
)
from frontend.desktop.modules.finance.shell_registration import (
    FINANCE_MODULE_ID,
    FINANCE_REQUIRED_PERMISSION,
    FINANCE_ROUTE_ID,
)
from frontend.desktop.modules.hr.shell_registration import (
    HR_MODULE_ID,
    HR_REQUIRED_PERMISSION,
    HR_ROUTE_ID,
)
from frontend.desktop.modules.inventory.shell_registration import (
    INVENTORY_MODULE_ID,
    INVENTORY_REQUIRED_PERMISSION,
    INVENTORY_ROUTE_ID,
)
from frontend.desktop.modules.products.shell_registration import (
    PRODUCTS_MODULE_ID,
    PRODUCTS_REQUIRED_PERMISSION,
    PRODUCTS_ROUTE_ID,
)
from frontend.desktop.modules.purchasing.shell_registration import (
    PURCHASING_MODULE_ID,
    PURCHASING_REQUIRED_PERMISSION,
    PURCHASING_ROUTE_ID,
)
from frontend.desktop.modules.sales_pos.shell_registration import (
    SALES_POS_MODULE_ID,
    SALES_POS_REQUIRED_PERMISSION,
    SALES_POS_ROUTE_ID,
)
from frontend.desktop.modules.transfers.shell_registration import (
    TRANSFERS_MODULE_ID,
    TRANSFERS_REQUIRED_PERMISSION,
    TRANSFERS_ROUTE_ID,
)
from frontend.desktop.shell.sidebar.navigation_item_definition import NavigationItemDefinition
from frontend.desktop.shell.sidebar.navigation_item_registry import NavigationItemRegistry

# SDLC-UI-012 — orden y grupos aprobados por el responsable (BACKLOG,
# Decisiones aprobadas 2026-11-02). Antes todo vivía en un solo grupo
# técnico `operacion` que se imprimía crudo como encabezado.
#   1. Inicio (Dashboard)   — no hay pantalla todavía; queda fuera del alcance.
#   2. Ventas y clientes    — POS, CRM, Repartos, WhatsApp (WhatsApp no tiene
#                             módulo de escritorio).
#   3. Abastecimiento y Distribución — Compras, Transferencias, Logística.
#   4. Inventarios y Producción — Inventario, Productos, Precios, Producción, Merma.
#   5. Administración       — Activos, Finanzas, RRHH, BI («Reportes»).
#   6. Sistema              — Configuración, siempre al final.
# Caja y Fidelidad no aparecían en la lista aprobada. Decisión del responsable
# (2026-12-08): el grupo «Ventas y clientes» abre con POS, Caja, Clientes (CRM),
# Fidelidad, en ese orden; Pedidos y Reparto (Repartos) va después.
GROUP_VENTAS = "Ventas y clientes"
GROUP_ABASTECIMIENTO = "Abastecimiento y Distribución"
GROUP_INVENTARIOS = "Inventarios y Producción"
GROUP_ADMINISTRACION = "Administración"
GROUP_SISTEMA = "Sistema"

_GROUP_ORDER = {
    GROUP_VENTAS: 20,
    GROUP_ABASTECIMIENTO: 30,
    GROUP_INVENTARIOS: 40,
    GROUP_ADMINISTRACION: 50,
    GROUP_SISTEMA: 60,
}


def _nav(*, group: str, **kwargs) -> NavigationItemDefinition:
    return NavigationItemDefinition(group=group, group_order=_GROUP_ORDER[group], **kwargs)


MIGRATED_MODULES_NAVIGATION_ITEMS: tuple[NavigationItemDefinition, ...] = (
    # --- Ventas y clientes ---
    _nav(
        item_id="nav.sales_pos", module_id=SALES_POS_MODULE_ID, route_id=SALES_POS_ROUTE_ID,
        label="Punto de Venta", icon=Icons.SALES, order=10, group=GROUP_VENTAS,
        required_permission=SALES_POS_REQUIRED_PERMISSION, keywords=("POS", "Ventas"),
    ),
    _nav(
        item_id="nav.cash_register", module_id=CASH_REGISTER_MODULE_ID, route_id=CASH_REGISTER_ROUTE_ID,
        label="Caja / Cortes Z", icon=Icons.CASH, order=20, group=GROUP_VENTAS,
        required_permission=CASH_REGISTER_REQUIRED_PERMISSION, keywords=("Turno", "Corte"),
    ),
    _nav(
        item_id="nav.customers_crm", module_id=CUSTOMERS_CRM_MODULE_ID, route_id=CUSTOMERS_CRM_ROUTE_ID,
        label="Clientes y CRM", icon=Icons.CUSTOMERS, order=30, group=GROUP_VENTAS,
        required_permission=CUSTOMERS_CRM_REQUIRED_PERMISSION,
    ),
    _nav(
        item_id="nav.fidelidad", module_id=FIDELIDAD_MODULE_ID, route_id=FIDELIDAD_ROUTE_ID,
        label="Fidelidad", icon=Icons.LOYALTY, order=40, group=GROUP_VENTAS,
        required_permission=FIDELIDAD_REQUIRED_PERMISSION, keywords=("Puntos", "Lealtad"),
    ),
    # Tarjetas de fidelidad ya no es entrada global: vive DENTRO de Fidelidad
    # como su propia sección (prompt maestro §5-6, LOY-29).
    _nav(
        item_id="nav.orders_delivery", module_id=ORDERS_DELIVERY_MODULE_ID, route_id=ORDERS_DELIVERY_ROUTE_ID,
        label="Pedidos y Reparto", icon=Icons.DELIVERY, order=50, group=GROUP_VENTAS,
        required_permission=ORDERS_DELIVERY_REQUIRED_PERMISSION, keywords=("Repartos", "Entregas"),
    ),
    # --- Abastecimiento y Distribución ---
    _nav(
        item_id="nav.purchasing", module_id=PURCHASING_MODULE_ID, route_id=PURCHASING_ROUTE_ID,
        label="Compras", icon=Icons.PURCHASES, order=60, group=GROUP_ABASTECIMIENTO,
        required_permission=PURCHASING_REQUIRED_PERMISSION, keywords=("Proveedores",),
    ),
    _nav(
        item_id="nav.transfers", module_id=TRANSFERS_MODULE_ID, route_id=TRANSFERS_ROUTE_ID,
        label="Transferencias", icon=Icons.TRANSFERS, order=70, group=GROUP_ABASTECIMIENTO,
        required_permission=TRANSFERS_REQUIRED_PERMISSION,
    ),
    # Logística (integración 32cfbf): contenedores, embarques y compra en origen.
    _nav(
        item_id="nav.logistics", module_id=LOGISTICS_MODULE_ID, route_id=LOGISTICS_ROUTE_ID,
        label="Logística", icon=Icons.DELIVERY, order=80, group=GROUP_ABASTECIMIENTO,
        required_permission=LOGISTICS_REQUIRED_PERMISSION, keywords=("Embarques", "Contenedores"),
    ),
    # --- Inventarios y Producción ---
    _nav(
        item_id="nav.inventory", module_id=INVENTORY_MODULE_ID, route_id=INVENTORY_ROUTE_ID,
        label="Inventario", icon=Icons.INVENTORY, order=90, group=GROUP_INVENTARIOS,
        required_permission=INVENTORY_REQUIRED_PERMISSION, keywords=("Existencias", "Almacén"),
    ),
    _nav(
        item_id="nav.products", module_id=PRODUCTS_MODULE_ID, route_id=PRODUCTS_ROUTE_ID,
        label="Productos", icon=Icons.PRODUCTS, order=100, group=GROUP_INVENTARIOS,
        required_permission=PRODUCTS_REQUIRED_PERMISSION, keywords=("Catálogo", "Recetas"),
    ),
    # Precios y Costos: construido y con datos detrás (esquema + migraciones
    # 149/150 + servicio de lectura). Su permiso es `PRECIOS.<accion>`, otorgable
    # desde Configuración → Seguridad → Permisos (migración 260).
    _nav(
        item_id="nav.pricing", module_id=PRICING_MODULE_ID, route_id=PRICING_ROUTE_ID,
        label="Precios y Costos", icon=Icons.FINANCE, order=110, group=GROUP_INVENTARIOS,
        required_permission=PRICING_REQUIRED_PERMISSION, keywords=("Listas de precios",),
    ),
    _nav(
        item_id="nav.meat_processing", module_id=MEAT_PROCESSING_MODULE_ID, route_id=MEAT_PROCESSING_ROUTE_ID,
        label="Producción", icon=Icons.PRODUCTION, order=120, group=GROUP_INVENTARIOS,
        required_permission=MEAT_PROCESSING_REQUIRED_PERMISSION, keywords=("Cárnico", "Despiece"),
    ),
    _nav(
        item_id="nav.losses", module_id=LOSSES_MODULE_ID, route_id=LOSSES_ROUTE_ID,
        label="Mermas y Pérdidas", icon=Icons.WARNING, order=130, group=GROUP_INVENTARIOS,
        required_permission=LOSSES_REQUIRED_PERMISSION,
    ),
    # --- Administración ---
    # Activos: módulo separado de Finanzas → «Activos fijos» (decisión
    # 2026-11-02, SDLC-UI-017). Su `shell_registration.py` explica su estado.
    _nav(
        item_id="nav.assets", module_id=ASSETS_MODULE_ID, route_id=ASSETS_ROUTE_ID,
        label="Activos", icon=Icons.ASSETS, order=140, group=GROUP_ADMINISTRACION,
        required_permission=ASSETS_REQUIRED_PERMISSION, keywords=("Mantenimiento",),
    ),
    _nav(
        item_id="nav.finance", module_id=FINANCE_MODULE_ID, route_id=FINANCE_ROUTE_ID,
        label="Finanzas", icon=Icons.FINANCE, order=150, group=GROUP_ADMINISTRACION,
        required_permission=FINANCE_REQUIRED_PERMISSION, keywords=("Contabilidad", "Tesorería"),
    ),
    _nav(
        item_id="nav.hr", module_id=HR_MODULE_ID, route_id=HR_ROUTE_ID,
        label="Recursos Humanos", icon=Icons.HR, order=160, group=GROUP_ADMINISTRACION,
        required_permission=HR_REQUIRED_PERMISSION, keywords=("RRHH", "Nómina", "Empleados"),
    ),
    # «Reportes» es Inteligencia de Negocios (decisión 2026-11-02).
    _nav(
        item_id="nav.business_intelligence", module_id=BUSINESS_INTELLIGENCE_MODULE_ID,
        route_id=BUSINESS_INTELLIGENCE_ROUTE_ID, label="Inteligencia de Negocios",
        icon=Icons.ANALYTICS, order=170, group=GROUP_ADMINISTRACION,
        required_permission=BUSINESS_INTELLIGENCE_REQUIRED_PERMISSION, keywords=("BI", "Reportes"),
    ),
    # --- Sistema ---
    _nav(
        item_id="nav.configuracion", module_id=CONFIGURACION_MODULE_ID, route_id=CONFIGURACION_ROUTE_ID,
        label="Configuración", icon=Icons.SETTINGS, order=180, group=GROUP_SISTEMA,
        required_permission=CONFIGURACION_REQUIRED_PERMISSION, keywords=("Ajustes",),
    ),
)


def register_migrated_modules_navigation(registry: NavigationItemRegistry) -> None:
    """Register every migrated module's nav item into `registry`. Called
    once by whatever composes the real shell — this module has no import-
    time side effects of its own."""
    for item in MIGRATED_MODULES_NAVIGATION_ITEMS:
        registry.register(item)
