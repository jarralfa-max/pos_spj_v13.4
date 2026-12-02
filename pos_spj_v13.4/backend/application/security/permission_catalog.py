"""Catálogo canónico de permisos — `MODULO -> [accion, ...]`.

Es el vocabulario completo de permisos otorgables del ERP: lo que la matriz de
Configuración → Seguridad → Permisos debe ofrecer, y contra lo que se contrasta
lo que ya está guardado en `rol_permisos(rol_id, modulo, accion, permitido)`.

Vive en `backend/application/` y no en `backend/security/` a propósito: agrega
el vocabulario que declaran los contextos acotados (`backend/application/<ctx>/
permissions.py`), así que depende de ellos y tiene que estar por encima. El
formato del código en sí (`permission_code`, `normalize_permission`) no depende
de nada y por eso vive abajo, en `backend/security/permissions/codes.py`.

CÓMO SE CONSTRUYE — dos fuentes, y ninguna es una lista copiada a mano:

1. DERIVADO (`_CONTEXT_PERMISSION_MODULES`). Cada contexto acotado ya declara
   su vocabulario granular en su propio `permissions.py` y exporta un
   `ALL_*_PERMISSIONS`. El catálogo los lee y los descompone en módulo+acción.
   El contexto es el dueño: añadir un permiso allí lo publica aquí solo, sin
   tocar este archivo. Esto es lo que evita la duplicación que §26 prohíbe.

2. DECLARADO (`_DECLARED_MODULE_ACTIONS`). Módulos que hoy no tienen contexto
   acotado que los declare. Cada entrada lleva anotada la evidencia que la
   sostiene — el sembrado de `migrations/m000_base_schema.py`, un docstring
   superviviente, o el test de arquitectura que fija el valor. No hay ninguna
   entrada inventada: si no pude sostenerla con evidencia viva, no está.

DEUDA CONOCIDA, declarada y no disimulada:

- Ya NO quedan contextos con códigos PLANOS. `pricing` migró el 2026-09-16 a
  `PRECIOS.<accion>`; `losses`, `suppliers` y `transfers` migraron en la
  auditoría de permisos 968e0bc (PER-04) a `MERMA.`, `PROVEEDORES.` y
  `TRANSFERENCIAS.<accion>`, con correspondencia 1:1 explícita en la migración
  347 (que traduce cualquier fila guardada con el código plano). Hasta entonces
  sus acciones NO eran otorgables desde la matriz: Mermas sólo existía para los
  roles de acceso total, y aprobar/despachar/recibir una transferencia se
  denegaba a todos. `FLAT_CODE_CONTEXTS` sigue existiendo, vacío, porque el test
  de arquitectura comprueba que no vuelva a crecer.
- `MERMA.crear/editar/eliminar` (gruesos del sembrado) quedan INERTES, como las
  gruesas de Inventario con la migración 179: Mermas tiene ahora dueño
  granular. `PROVEEDORES` y `TRANSFERENCIAS` conservan sus gruesas DECLARADAS
  porque sus verificadores de sesión las usan de respaldo (ver abajo).
- `FINANZAS` y `CLIENTES_CRM` son claves que el menú lateral canónico exige
  (`frontend/desktop/modules/{finance,customers_crm}/shell_registration.py`)
  pero que el sembrado de roles NO otorga: ahí siembra `FINANZAS_UNIFICADAS` y
  `CLIENTES`. Es una divergencia real y preexistente entre el menú y los roles
  sembrados — se declara para que la entrada del menú sea otorgable, pero
  ningún rol de sistema la trae de fábrica.
"""
from __future__ import annotations

from importlib import import_module

from backend.security.permissions.codes import split_permission
from backend.security.permissions.descriptor import (
    PermissionCondition,
    PermissionDescriptor,
    describe_permission,
)

#: Contextos acotados que ya declaran vocabulario punteado `MODULO.accion`.
#: El catálogo los importa y deriva sus entradas. Que un contexto no esté aquí
#: significa que aún no tiene `permissions.py` con códigos punteados.
_CONTEXT_PERMISSION_MODULES = (
    "backend.application.analytics.permissions",
    "backend.application.assets.permissions",
    "backend.application.cash_register.permissions",
    "backend.application.configuracion.permissions",
    "backend.application.crm.permissions",
    "backend.application.customers.permissions",
    "backend.application.finance.permissions",
    "backend.application.hr.permissions",
    "backend.application.inventory.permissions",
    "backend.application.logistics.permissions",
    "backend.application.loyalty.permissions",
    "backend.application.losses.permissions",
    "backend.application.loyalty_cards.permissions",
    "backend.application.meat_processing.permissions",
    "backend.application.orders_delivery.permissions",
    "backend.application.pricing.permissions",
    "backend.application.procurement.permissions",
    "backend.application.products.permissions",
    "backend.application.quality.permissions",
    "backend.application.quotes.permissions",
    "backend.application.sales.permissions",
    "backend.application.suppliers.permissions",
    "backend.application.transfers.permissions",
)

#: Contextos cuyos códigos siguen siendo planos (`LOSSES_VIEW`) y por eso no
#: entran al catálogo. No es una allowlist para tapar un fallo (§16): es el
#: registro explícito de una migración pendiente, y el test de arquitectura lo
#: usa para comprobar que la lista no crece.
FLAT_CODE_CONTEXTS: tuple[str, ...] = ()

#: Las 5 acciones gruesas que `m000_base_schema._seed_system_roles()` otorga a
#: TODOS los módulos que siembra. Cualquier módulo del sembrado las tiene.
_SEEDED_COARSE_ACTIONS = ("ver", "crear", "editar", "eliminar", "exportar")

#: Módulos que siembra `_seed_system_roles()` en `rol_permisos`. Están en el
#: catálogo porque hay filas reales en la base con ese módulo: si faltaran, la
#: matriz de permisos mostraría filas huérfanas imposibles de reotorgar.
_SEEDED_MODULES = (
    "DASHBOARD", "POS", "INVENTARIO", "PRODUCTOS", "CLIENTES", "COMPRAS",
    "CAJA", "REPORTES_BI", "FINANZAS_UNIFICADAS", "TESORERIA", "RRHH",
    "CONFIGURACION", "USUARIOS", "DELIVERY", "COTIZACIONES", "MERMA",
    "PROVEEDORES", "PRODUCCION", "TRANSFERENCIAS",
)

#: Entradas declaradas a mano, cada una con su evidencia. El ORDEN importa:
#: `tests/architecture/test_settings_permission_catalog.py` compara
#: `CANONICAL_MODULE_PERMISSIONS["CONFIG_SEGURIDAD"] == ["ver", "editar"]` por
#: igualdad de lista, así que estas acciones se emiten en el orden declarado y
#: no alfabéticamente.
_DECLARED_MODULE_ACTIONS: dict[str, tuple[str, ...]] = {
    # Stubs de las tres entradas de Configuración del menú anterior. El test
    # SET-1 fija estos valores exactos para que no se renombren en silencio.
    "CONFIG_HARDWARE": ("ver",),
    "CONFIG_MODULOS": ("ver",),
    "CONFIG_SEGURIDAD": ("ver", "editar"),

    # Ciclo de vida de valores de Configuración (borrador -> aprobar ->
    # activar -> rollback). Ningún contexto acotado lo declara: los parámetros
    # de negocio se editan en la pantalla de SU módulo, no en Configuración
    # (decisión del usuario, 2026-10-04); el vocabulario lo fija SET-1 en
    # tests/architecture/test_settings_permission_catalog.py.
    "CONFIGURACION": ("valor.crear", "valor.aprobar", "valor.activar", "valor.rollback"),

    # Dispositivos y Salida de Documentos: `configuracion/permissions.py` sólo
    # declara lo que la pantalla de Configuración necesita, no el vocabulario
    # completo de estos dos ámbitos, y ninguno tiene contexto acotado propio.
    # Estas acciones las fija SET-1 en
    # tests/architecture/test_settings_permission_catalog.py.
    "DISPOSITIVOS": ("probar", "diagnostico.ver"),
    "DOCUMENTOS": ("trabajo.reintentar", "reimprimir_sensible", "etiqueta.imprimir"),

    # Códigos planos previos a BI-2 que siguen otorgados en instalaciones
    # existentes. Se conservan por compatibilidad hacia atrás, tal como exige
    # tests/architecture/test_analytics_permissions_are_granular.py.
    #
    # La lista NO es la del test, que sólo nombra cinco: es la de
    # `SECTION_PERMISSION`
    # (backend/application/analytics/services/bi_dashboard_service.py), que es
    # código VIVO y decide qué secciones del tablero ve cada quien. Una sección
    # cuyo código no esté aquí no es otorgable desde la matriz de permisos y
    # queda invisible para todo el mundo salvo el administrador.
    "INTELIGENCIA_BI": (
        "ver", "ver_ventas", "ver_inventario", "ver_compras", "ver_caja",
        "ver_clientes", "ver_proveedores", "ver_finanzas", "ver_merma",
        "exportar", "configurar",
    ),

    # Entrada gruesa de Transferencias. Desde PER-04 el contexto publica su
    # vocabulario granular; estas cuatro se conservan porque
    # backend/application/transfers/session_authorization.py las usa de
    # respaldo (`ver` → páginas de consulta, `crear` → captura de solicitud).
    "TRANSFERENCIAS": ("ver", "crear", "recibir", "cancelar"),

    # Gruesas de Proveedores: el respaldo que decidió el usuario (2026-09-16)
    # en backend/application/suppliers/session_authorization.py usa `editar`
    # y `eliminar`. Sin declararlas, las filas sembradas quedarían huérfanas
    # en la matriz: visibles para la sesión pero imposibles de retirar.
    "PROVEEDORES": _SEEDED_COARSE_ACTIONS,

    # Catálogo legado de Clientes (4 acciones). Documentado en el docstring de
    # backend/application/customers/permissions.py. Se conserva otorgable
    # porque hay roles que ya lo tienen; el código nuevo usa CLIENTES.*
    # granular.
    "CLIENTES": ("ver", "crear", "editar", "credito"),

    # Claves que el menú lateral canónico exige y el sembrado NO otorga (ver
    # la nota de deuda en el docstring del módulo).
    "FINANZAS": _SEEDED_COARSE_ACTIONS,
    "CLIENTES_CRM": _SEEDED_COARSE_ACTIONS,
}


def _derived_module_actions() -> dict[str, list[str]]:
    """Acciones que publican los contextos acotados, por módulo.

    Un contexto que no importe se propaga como error en vez de omitirse: un
    hueco silencioso en el vocabulario de permisos haría que la matriz dejara
    de ofrecer acciones que los casos de uso sí exigen, y nadie lo notaría
    hasta que a alguien le faltara un permiso que no puede otorgarse.
    """
    derived: dict[str, list[str]] = {}
    for dotted in _CONTEXT_PERMISSION_MODULES:
        module = import_module(dotted)
        codes: set[str] = set()
        for name in dir(module):
            if name.startswith("ALL_") and name.endswith("_PERMISSIONS"):
                codes.update(getattr(module, name))
        for code in codes:
            module_key, action = split_permission(code)
            if not module_key:
                # Código plano en un contexto que se declaró punteado.
                continue
            bucket = derived.setdefault(module_key, [])
            if action not in bucket:
                bucket.append(action)
    return derived


def _build_catalog() -> dict[str, list[str]]:
    catalog: dict[str, list[str]] = {}
    derived = _derived_module_actions()

    def add(module_key: str, actions) -> None:
        bucket = catalog.setdefault(module_key, [])
        for action in actions:
            if action not in bucket:
                bucket.append(action)

    # 1. Declarado primero, para que su orden sobreviva a la igualdad de lista
    #    que comprueban los tests de SET-1.
    for module_key, actions in _DECLARED_MODULE_ACTIONS.items():
        add(module_key, actions)

    # 2. Acciones gruesas del sembrado, SÓLO para módulos sin contexto acotado
    #    que los declare.
    #
    #    Cuando un módulo sí tiene dueño, su vocabulario granular SUSTITUYE al
    #    stub grueso — no se le suma. Es lo que documenta la migración 179 para
    #    Inventario: al adoptar el catálogo granular, las acciones gruesas
    #    anteriores quedaron "inertes" en `rol_permisos` y NO se expandieron a
    #    las granulares, porque hacerlo habría sido escalamiento de privilegios.
    #    Añadir aquí `INVENTARIO.editar` volvería a hacer otorgable justo el
    #    permiso grueso que esa migración retiró. Tres tests de lockstep
    #    (INVENTARIO, PRODUCTOS, CAJA) exigen igualdad exacta entre catálogo y
    #    contexto, y son los que fijan esta regla.
    for module_key in _SEEDED_MODULES:
        if module_key in derived:
            continue
        add(module_key, _SEEDED_COARSE_ACTIONS)

    # 3. Vocabulario granular de los contextos acotados, en orden estable.
    for module_key, actions in derived.items():
        add(module_key, sorted(actions))

    return catalog


#: `MODULO -> [accion, ...]`. Construido una sola vez al importar.
CANONICAL_MODULE_PERMISSIONS: dict[str, list[str]] = _build_catalog()


#: Condiciones que acotan un permiso FUERA de su nombre (SDLC-ARQ-PERM-005).
#: Cada entrada lleva la evidencia del código vivo que la aplica; el valor
#: vigente sigue en su tabla o parámetro, esto sólo lo hace visible.
PERMISSION_CONDITIONS: dict[str, tuple[PermissionCondition, ...]] = {
    # backend/infrastructure/db/repositories/cash_register/operation_limits.py
    # (tope vigente por tipo de operación; sin fila, tope 0).
    "CAJA.movimiento.autorizar_exceso": (PermissionCondition(
        "monetary_limit", "cash_operation_limits",
        "Autoriza movimientos de Caja por encima del umbral vigente"),),
    # backend/infrastructure/db/repositories/procurement/purchase_limit_repository.py
    # (máximos por transacción/día/mes de cada usuario).
    "COMPRAS.limite.sobrescribir": (PermissionCondition(
        "monetary_limit", "user_purchase_limits",
        "Autoriza compras por encima del límite del usuario"),),
    # backend/application/losses/approval.py:39,64 (umbral gobernado por sucursal).
    "MERMA.aprobar_sobre_limite": (PermissionCondition(
        "threshold", "configuracion:losses.approval.manager_threshold_pct",
        "Aprueba mermas por encima del umbral de la sucursal"),),
}


def catalog_entries(module: str | None = None) -> tuple[PermissionDescriptor, ...]:
    """Contrato consultable del catálogo para la UI de administración.

    Un descriptor por cada código otorgable, con módulo, acción, recurso,
    ámbito y condiciones. ``module`` filtra (insensible a mayúsculas).
    """
    wanted = module.strip().upper() if module else None
    salida: list[PermissionDescriptor] = []
    for module_key, actions in CANONICAL_MODULE_PERMISSIONS.items():
        if wanted and module_key != wanted:
            continue
        for action in actions:
            code = f"{module_key}.{action}"
            salida.append(describe_permission(code, PERMISSION_CONDITIONS.get(code, ())))
    return tuple(salida)
