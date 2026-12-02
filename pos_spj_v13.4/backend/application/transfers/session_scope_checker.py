"""Alcance por sucursal REAL para Transferencias.

POR QUÉ EXISTE — medido el 2026-09-17, no deducido:

`CreateTransferRequestUseCase` YA pide alcance sobre el origen
(`authorization.require(..., branch_id=command.origin_node.branch_id)`), pero
`TransferAuthorizationPolicy.require` sólo lo evalúa `if self._scopes is not
None`, y la raíz de composición construía la política con UN solo argumento:
`TransferAuthorizationPolicy(permission_checker)`. Resultado: `_scopes` era
`None` en producción y esa comprobación **no se ejecutaba nunca**. La única
implementación del puerto en todo el árbol era un doble de test, y la guardia
que parecía cubrirlo sólo comprueba que la cadena `can_access_transfer_scope`
APAREZCA en el código fuente — pasa en verde sobre un protocolo que nadie
implementa.

Es decir: Transferencias no tenía ningún control de alcance por sucursal.

QUÉ NO HACE, dicho explícitamente:

* `warehouse_id` / `location_id` se RESUELVEN a su sitio (SDLC-ARQ-SCOPE-001):
  ubicación → almacén (`storage_locations`) → sitio dueño (`warehouses.branch_id`).
  Ese sitio es el que se coteja con el alcance. Un nodo incoherente (almacén de
  otra sucursal que la declarada, ubicación de otro almacén) o un almacén que no
  existe se NIEGA, también con alcance global: no se puede afirmar dónde ocurre.
  Un nodo de almacén sin sucursal (planta, almacén central, operación logística)
  ya no necesita una sucursal «activa» declarada: vale la del almacén. Nada de
  esto lee la sesión, así que el resultado no depende de la sucursal activa.
* No hay escape global por permiso. Desde la auditoría de permisos 968e0bc
  (PER-04) `TRANSFERENCIAS.ver.todas_sucursales` YA es otorgable, pero el
  alcance de Transferencias lo decide la asignación (decisión del usuario,
  2026-09-17: la palanca es la asignación, no el permiso). El administrador y
  el dueño pasan porque su rol vale en toda la empresa: es `AccessScopeResolver`,
  el mismo de la sesión, a través de `BranchScopeQueryService`.
* `branch_id` vacío NIEGA, salvo alcance global explícito (SDLC-ARQ-PERM-003;
  decisión del responsable, 2026-11-02: las transferencias siempre van a
  sucursal). Lo que no recae sobre una sucursal no llega hasta aquí:
  `TransferAuthorizationPolicy.require` sólo pregunta por las patas declaradas.
"""

from __future__ import annotations

from backend.application.security.branch_scope_query_service import (
    BranchScopeQueryService,
)
from backend.infrastructure.db.repositories.inventory.warehouse_repository import (
    WarehouseRepository,
)


class TransferSessionScopeChecker:
    """`TransferScopeChecker` respaldado por el alcance real del usuario."""

    def __init__(self, connection) -> None:
        self._scope = BranchScopeQueryService(connection)
        self._warehouses = _SafeWarehouseLookup(connection)

    def can_access_transfer_scope(
        self, *, user_id: str, branch_id: str | None,
        warehouse_id: str | None = None, location_id: str | None = None,
    ) -> bool:
        if not str(user_id or "").strip():
            return False
        objetivo = self._site_of(branch_id, warehouse_id, location_id)
        if objetivo is None:
            return False
        permitidas = self._scope.allowed_branch_ids(user_id)
        if permitidas is None:  # alcance global
            return True
        return bool(objetivo) and objetivo in set(permitidas)

    def _site_of(self, branch_id, warehouse_id, location_id) -> str | None:
        """Sitio real del nodo; ``None`` si el nodo es incoherente o desconocido.

        Sólo sucursal: la sucursal declarada (vacía = ``""``, que sólo el alcance
        global deja pasar, como antes)."""
        declarada = str(branch_id or "").strip()
        almacen = str(warehouse_id or "").strip()
        ubicacion = str(location_id or "").strip()
        if ubicacion:
            fila = self._warehouses.get_location(ubicacion)
            if fila is None:
                return None
            del_almacen = str(fila.get("warehouse_id") or "").strip()
            if almacen and almacen != del_almacen:
                return None
            almacen = del_almacen
        if not almacen:
            return declarada
        fila = self._warehouses.get_warehouse(almacen)
        sitio = str((fila or {}).get("branch_id") or "").strip()
        if not sitio or (declarada and declarada != sitio):
            return None
        return sitio


class _SafeWarehouseLookup:
    """Lectura de almacén/ubicación que falla cerrado: una base sin las tablas
    de Inventario (o un error de lectura) responde «no existe», y el nodo se
    niega en vez de pasar."""

    def __init__(self, connection) -> None:
        self._repo = WarehouseRepository(connection)

    def get_warehouse(self, warehouse_id: str) -> dict | None:
        try:
            return self._repo.get_warehouse(warehouse_id)
        except Exception:
            return None

    def get_location(self, location_id: str) -> dict | None:
        try:
            return self._repo.get_location(location_id)
        except Exception:
            return None
