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

Consecuencias (respuesta del responsable, 2026-12-01; fase C de la integración
ronda 3): los hechos de OTRAS áreas se aceptan SÓLO si son consecuencia de una
operación que la estación sí tiene permitida Y traen el identificador de esa
operación de origen. Ejemplo POS: el asiento de la venta, su movimiento de
inventario y los puntos ganados por esa venta pasan; un asiento suelto, un ajuste
manual de inventario o puntos sin venta de origen van a cuarentena.

* ``OWN_CONTEXTS_BY_CAPABILITY``: el área de la capacidad (sin más requisito).
* ``CONSEQUENCE_CONTEXTS_BY_CAPABILITY``: áreas que la capacidad toca como
  consecuencia; exigen ``origin_of(payload)`` con un módulo de origen propio de
  ESA capacidad y un identificador no vacío.
* El origen se lee de lo que los productores ya publican: Finanzas
  ``source_module`` + ``source_document_id`` (motor de pólizas), Inventario
  ``document_module`` / ``source_document_type`` + ``source_document_id``
  (movimientos y reservas), Fidelidad ``ledger.sale_id`` / ``sale_id``, Sorteos
  ``source_sale_id``. ``correlation_id``/``causation_id`` del sobre no los llena
  hoy ninguno de estos contextos, por eso no se usan.

Riesgo residual (SDLC-SEC-007, depende del Slice 7): el central no valida el
permiso del USUARIO; dentro de lo que su estación permite, un usuario sin
permiso puede enviar eventos.

Puro: sin dependencias de infraestructura.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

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

#: Áreas propias de cada capacidad (`ReplicationSource.name`).
OWN_CONTEXTS_BY_CAPABILITY: dict[str, frozenset[str]] = {
    "SALES": frozenset({"sales", "quotes"}),
    "CASH": frozenset({"cash_register"}),
    "RETURNS": frozenset({"sales"}),
    "CUSTOMERS": frozenset({"customers", "customer_privacy", "customer_credit", "crm",
                            "customer_service", "loyalty_cards"}),
    "INVENTORY": frozenset({"inventory"}),
    "RECEIVING": frozenset({"procurement"}),
    "TRANSFERS": frozenset({"transfers"}),
    "PRODUCTION": frozenset({"meat_processing"}),
    "BUTCHERY": frozenset({"meat_processing"}),
    "LOSSES": frozenset({"losses"}),
    "ORDERS_DELIVERY": frozenset({"orders_delivery", "logistics"}),
    "PURCHASING": frozenset({"procurement", "suppliers"}),
    "FINANCE": frozenset({"finance"}),
    "HR": frozenset({"hr"}),
    "PRICING": frozenset({"pricing", "products"}),
    # SDLC-SYNC-006: usuarios, roles y asignaciones sólo desde ADMIN (D4).
    "CONFIGURATION": frozenset({"organization", "security"}),
}

#: Áreas que cada capacidad toca sólo como consecuencia de su operación (con origen).
CONSEQUENCE_CONTEXTS_BY_CAPABILITY: dict[str, frozenset[str]] = {
    "SALES": frozenset({"inventory", "finance", "loyalty", "loyalty_cards",
                        "commercial_instruments", "sweepstakes", "customer_credit"}),
    "CASH": frozenset({"finance"}),
    "RETURNS": frozenset({"inventory", "finance", "loyalty", "commercial_instruments",
                          "customer_credit"}),
    "CUSTOMERS": frozenset(),
    "INVENTORY": frozenset({"costing", "finance"}),
    "RECEIVING": frozenset({"inventory", "quality", "logistics", "finance"}),
    "TRANSFERS": frozenset({"inventory", "logistics", "finance"}),
    "PRODUCTION": frozenset({"inventory", "costing", "quality", "finance"}),
    "BUTCHERY": frozenset({"inventory", "costing", "finance"}),
    "LOSSES": frozenset({"inventory", "finance"}),
    "ORDERS_DELIVERY": frozenset({"sales", "customers", "finance"}),
    "PURCHASING": frozenset({"logistics", "finance"}),
    "FINANCE": frozenset(),
    "HR": frozenset({"finance"}),
    "PRICING": frozenset(),
    "CONFIGURATION": frozenset(),
}

#: Todo lo que una capacidad puede llegar a escribir (compatibilidad: antes era la
#: única tabla y no distinguía propias de consecuencias).
CONTEXTS_BY_CAPABILITY: dict[str, frozenset[str]] = {
    c: OWN_CONTEXTS_BY_CAPABILITY[c] | CONSEQUENCE_CONTEXTS_BY_CAPABILITY[c]
    for c in OWN_CONTEXTS_BY_CAPABILITY
}

#: Nombres de módulo de origen que usan los productores → contexto de replicación.
#: Evidencia: `PostingReference("cash", shift_id…)` (cierre de turno),
#: `PostingReference("production", …)` (ajuste de producción), `"treasury"`
#: (depósito confirmado por Tesorería: es de Finanzas), `"ventas"` (legado).
ORIGIN_MODULE_ALIASES: dict[str, str] = {
    "cash": "cash_register", "production": "meat_processing", "treasury": "finance",
    "ventas": "sales",
}

#: Tipo de documento de origen → contexto (Inventario: movimientos y reservas).
ORIGIN_DOCUMENT_TYPES: dict[str, str] = {
    "SALE": "sales", "SALE_RETURN": "sales", "SALE_REVERSAL": "sales",
    "CUSTOMER_ORDER": "orders_delivery", "CUSTOMER_ORDER_RETURN": "orders_delivery",
    "DELIVERY_ORDER": "orders_delivery", "DRIVER_CASH_COLLECTION": "orders_delivery",
    "DRIVER_SETTLEMENT": "orders_delivery",
    "PRODUCTION_ORDER": "meat_processing", "PROCESSING_ORDER": "meat_processing",
    "PRODUCTION": "meat_processing", "TRANSFER": "transfers", "LOSS_CASE": "losses",
    "PURCHASE_RETURN": "procurement", "QUALITY_SAMPLE": "quality",
}

#: Claves que nombran directamente la operación de origen.
_DIRECT_ORIGIN_KEYS: tuple[tuple[str, str], ...] = (
    ("sale_id", "sales"), ("source_sale_id", "sales"),
)
_MODULE_KEYS = ("document_module", "source_module", "origin_module")
_TYPE_KEYS = ("source_document_type",)
_ID_KEYS = ("source_document_id",)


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
    """¿Puede la estación llegar a escribir ese contexto (propio o consecuencia)?
    Para decidir un hecho concreto usa ``allows_fact``."""
    contexto = context_of(aggregate_type)
    return bool(contexto) and any(contexto in CONTEXTS_BY_CAPABILITY.get(c, frozenset())
                                  for c in capabilities)


def _texto(valor) -> str:
    return str(valor).strip() if valor not in (None, "") else ""


def _origin_in(datos: Mapping[str, Any], contexto: str) -> tuple[str, str] | None:
    for clave, modulo in _DIRECT_ORIGIN_KEYS:
        if _texto(datos.get(clave)):
            return modulo, _texto(datos.get(clave))
    ident = next((_texto(datos.get(k)) for k in _ID_KEYS if _texto(datos.get(k))), "")
    if not ident:
        return None
    for clave in _MODULE_KEYS:
        modulo = _texto(datos.get(clave)).lower()
        modulo = ORIGIN_MODULE_ALIASES.get(modulo, modulo)
        if modulo and modulo != contexto:
            return modulo, ident
    for clave in _TYPE_KEYS:
        modulo = ORIGIN_DOCUMENT_TYPES.get(_texto(datos.get(clave)).upper())
        if modulo and modulo != contexto:
            return modulo, ident
    return None


def origin_of(aggregate_type: str,
              payload: Mapping[str, Any] | None) -> tuple[str, str] | None:
    """(contexto de origen, identificador) de la operación que produjo el hecho, o
    None si no trae ninguna (o sólo se refiere a su propia área). Mira el payload y
    sus objetos de primer nivel (p. ej. ``ledger`` de Fidelidad)."""
    if not isinstance(payload, Mapping):
        return None
    contexto = context_of(aggregate_type)
    origen = _origin_in(payload, contexto)
    if origen is not None:
        return origen
    for valor in payload.values():
        if isinstance(valor, Mapping):
            origen = _origin_in(valor, contexto)
            if origen is not None:
                return origen
    return None


#: Contexto de la réplica de seguridad (SDLC-SYNC-006).
SECURITY_CONTEXT = "security"


def security_baseline_run_id(aggregate_type: str,
                             payload: Mapping[str, Any] | None) -> str | None:
    """Corrida del inventario inicial de seguridad que trae el hecho, o None si no
    es una foto de seguridad marcada como inventario inicial (D4, DV4). Que sea
    la PRIMERA corrida de la estación lo decide quien guarda el estado."""
    if context_of(aggregate_type) != SECURITY_CONTEXT or not isinstance(payload, Mapping):
        return None
    if payload.get("baseline") is not True:
        return None
    return _texto(payload.get("baseline_run_id")) or None


def allows_fact(capabilities: Iterable[str], aggregate_type: str,
                payload: Mapping[str, Any] | None) -> bool:
    """Un hecho pasa si es del área propia de alguna capacidad de la estación, o si
    es consecuencia de una operación de ESA capacidad y trae su identificador."""
    capacidades = tuple(capabilities)
    contexto = context_of(aggregate_type)
    if not contexto:
        return False
    if any(contexto in OWN_CONTEXTS_BY_CAPABILITY.get(c, frozenset()) for c in capacidades):
        return True
    origen = origin_of(aggregate_type, payload)
    if origen is None:
        return False
    modulo, _ident = origen
    return any(contexto in CONSEQUENCE_CONTEXTS_BY_CAPABILITY.get(c, frozenset())
               and modulo in OWN_CONTEXTS_BY_CAPABILITY.get(c, frozenset())
               for c in capacidades)


__all__ = [
    "ALL_CAPABILITIES", "CAPABILITIES_BY_STATION_TYPE", "CONSEQUENCE_CONTEXTS_BY_CAPABILITY",
    "CONTEXTS_BY_CAPABILITY", "ORIGIN_DOCUMENT_TYPES", "ORIGIN_MODULE_ALIASES",
    "OWN_CONTEXTS_BY_CAPABILITY", "allows_context", "allows_fact", "capabilities_for",
    "context_of", "origin_of", "SECURITY_CONTEXT", "security_baseline_run_id",
]
