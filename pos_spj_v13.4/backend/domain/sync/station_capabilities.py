"""Qué hechos puede enviar cada estación al central (SDLC-SEC-003).

Decisión del responsable (2026-12-01): capacidades derivadas del tipo de estación

* POS: ventas, caja y turnos, devoluciones, clientes.
* WAREHOUSE: inventario, recepciones, transferencias.
* PRODUCTION: producción, despiece, mermas.
* LOGISTICS: pedidos y repartos, transferencias.
* BACK_OFFICE: compras, finanzas, RRHH, precios.
* ADMIN: todo lo anterior y configuración.
* KIOSK: ninguna de escritura.

El central valida el contexto de cada sobre (`aggregate_type` = «<contexto>.<agregado>»)
contra las capacidades de la estación; un hecho no permitido va a cuarentena (no
se borra) y queda como conflicto para el administrador.

SUPUESTO (pendiente de confirmar, ver informe de integración ronda 3): una
operación escribe también los hechos de sus consecuencias en otros contextos —la
venta asienta en Finanzas, descuenta Inventario y acumula Fidelidad—. Esos
contextos se incluyen en la capacidad que los produce (`CONTEXTS_BY_CAPABILITY`),
porque ponerlos en cuarentena detendría la sincronización de toda estación POS.

Puro: sin dependencias de infraestructura.
"""

from __future__ import annotations

from typing import Iterable

#: Capacidades por tipo de estación (vocabulario del enrolamiento).
CAPABILITIES_BY_STATION_TYPE: dict[str, frozenset[str]] = {
    "POS": frozenset({"SALES", "CASH", "RETURNS", "CUSTOMERS"}),
    "WAREHOUSE": frozenset({"INVENTORY", "RECEIVING", "TRANSFERS"}),
    "PRODUCTION": frozenset({"PRODUCTION", "BUTCHERY", "LOSSES"}),
    "LOGISTICS": frozenset({"ORDERS_DELIVERY", "TRANSFERS"}),
    "BACK_OFFICE": frozenset({"PURCHASING", "FINANCE", "HR", "PRICING"}),
    "KIOSK": frozenset(),
}
CAPABILITIES_BY_STATION_TYPE["ADMIN"] = frozenset().union(
    *CAPABILITIES_BY_STATION_TYPE.values(), {"CONFIGURATION"})

ALL_CAPABILITIES = CAPABILITIES_BY_STATION_TYPE["ADMIN"]

#: Contextos de replicación (`ReplicationSource.name`) que escribe cada capacidad:
#: el propio y los de sus consecuencias (ver SUPUESTO arriba).
CONTEXTS_BY_CAPABILITY: dict[str, frozenset[str]] = {
    "SALES": frozenset({"sales", "inventory", "finance", "loyalty", "loyalty_cards",
                        "commercial_instruments", "sweepstakes", "customer_credit", "quotes"}),
    "CASH": frozenset({"cash_register", "finance"}),
    "RETURNS": frozenset({"sales", "inventory", "finance", "loyalty",
                          "commercial_instruments", "customer_credit"}),
    "CUSTOMERS": frozenset({"customers", "customer_privacy", "customer_credit", "crm",
                            "customer_service", "loyalty_cards"}),
    "INVENTORY": frozenset({"inventory", "costing", "finance"}),
    "RECEIVING": frozenset({"procurement", "inventory", "quality", "logistics", "finance"}),
    "TRANSFERS": frozenset({"transfers", "inventory", "logistics", "finance"}),
    "PRODUCTION": frozenset({"meat_processing", "inventory", "costing", "quality", "finance"}),
    "BUTCHERY": frozenset({"meat_processing", "inventory", "costing", "finance"}),
    "LOSSES": frozenset({"losses", "inventory", "finance"}),
    "ORDERS_DELIVERY": frozenset({"orders_delivery", "logistics", "sales", "customers",
                                  "finance"}),
    "PURCHASING": frozenset({"procurement", "suppliers", "logistics", "finance"}),
    "FINANCE": frozenset({"finance"}),
    "HR": frozenset({"hr", "finance"}),
    "PRICING": frozenset({"pricing", "products"}),
    "CONFIGURATION": frozenset({"organization"}),
}


def capabilities_for(station_type: str | None,
                     stored: Iterable[str] | None = None) -> frozenset[str]:
    """Las capacidades guardadas de la estación si las tiene; si no, las de su tipo.
    Un tipo desconocido no tiene ninguna (falla cerrado)."""
    guardadas = frozenset(str(c).strip().upper() for c in (stored or ()) if str(c).strip())
    if guardadas:
        return guardadas & ALL_CAPABILITIES
    return CAPABILITIES_BY_STATION_TYPE.get(str(station_type or "").strip().upper(),
                                            frozenset())


def context_of(aggregate_type: str) -> str:
    return str(aggregate_type or "").split(".", 1)[0].strip().lower()


def allows_context(capabilities: Iterable[str], aggregate_type: str) -> bool:
    contexto = context_of(aggregate_type)
    return bool(contexto) and any(contexto in CONTEXTS_BY_CAPABILITY.get(c, frozenset())
                                  for c in capabilities)


__all__ = [
    "ALL_CAPABILITIES", "CAPABILITIES_BY_STATION_TYPE", "CONTEXTS_BY_CAPABILITY",
    "allows_context", "capabilities_for", "context_of",
]
