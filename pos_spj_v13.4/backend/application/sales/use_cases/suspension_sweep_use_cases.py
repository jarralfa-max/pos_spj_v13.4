"""ExpireSuspendedSalesUseCase (POS-15/§41: "Expire").

SALES-9 already built `ExpireOrphanedInventoryReservationsUseCase`, but it
only releases a stale INVENTORY hold (`stock_reservas.expires_at`, a 30-
minute TTL) — it never touches the SALE itself. A suspended sale whose
reservation already expired that way is left exactly where it was:
`status=SUSPENDED`, still holding a now-stale `inventory_reservation_id`
that Inventory has already silently released underneath it. This is the
real gap POS-15 closes: a system sweep for the SALE aggregate's own
suspension age, not just its inventory side-effect.

SDLC-SALES-004 (decisión del responsable 2026-11-02: «vigencia → al cerrar
caja u 8 h»):

- La vigencia por omisión es `DEFAULT_MAX_AGE_HOURS` (8 h). El ciclo periódico
  del shell barre con ella (`loyalty_sales_tick`) y el cierre de caja barre las
  suspendidas de ESE cajero en esa sucursal (`wiring.on_cash_shift_closed`).
- Cada venta va en su propia unidad de trabajo: si una falla (no se pudo
  soltar su reserva, otra sesión la tocó, …) se reporta y las demás siguen.
  Antes una sola falla deshacía y abortaba el lote completo.
- No se inventa un usuario «sistema» con permisos: Inventario concede a la expiración sólo
  liberar la reserva (`SALES_SUSPENSION_EXPIRY_GRANT`), en nombre de quien
  suspendió la venta. El evento CANCELLED sale a nombre de esa misma persona y
  lleva `customer_id`/`loyalty_redeemed`, como la cancelación manual, para que
  Fidelidad devuelva lo canjeado.
- Auditoría (decisión del responsable 2026-12-08): la liberación registra
  AMBOS — qué proceso la liberó (`released_by`: el barrido periódico de 8 h o
  el cierre de caja, con quien cerró el turno y el turno) y quién suspendió la
  venta (`suspended_by_user_id`). Va en la fila RELEASED de
  `inventory_audit_log` (`after_json`, `source_module`), en el evento de
  Inventario y en el SALE_CANCELLED de Ventas.
- Auditoría transversal (decisión del responsable 2026-12-09): cada expiración
  deja además una fila `ventas.expirar_suspendida` en `audit_logs` (pantalla
  Auditoría) con actor `SYSTEM_ACTOR` —el proceso, no una persona—, la venta,
  la reserva liberada, el disparador, quién la suspendió y, en el cierre de
  caja, quién operó el Corte Z. Va en la misma transacción que la expiración:
  si la fila no se puede escribir, esa venta no expira (queda en `failures`) y
  el siguiente barrido la reintenta.
- La concesión de Inventario NO se asigna a ningún rol (misma decisión): es
  una `IntegrationGrant` declarada en código por el dueño, que sólo concede al
  operador delegado de ESTE proceso; no está en el catálogo de permisos ni en
  ninguna siembra, y el proceso de fondo no necesita que nadie la tenga.
- Una venta suspendida con pagos vivos no se cancela: el dominio de hoy no
  permite llegar ahí (los pagos sólo se registran en CHECKOUT_PENDING y sólo
  ACTIVE pasa a SUSPENDED), así que sería un dato heredado; se reporta para
  cancelarla a mano (`CancelSaleUseCase` anula cada pago con su permiso).

A system sweep, not a per-cashier action — no `SalesPermissions` gate,
same reasoning as `ExpireOrphanedInventoryReservationsUseCase` and CRM's
own time-based automation trigger sweep.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from backend.application.sales.audit import record_sales_audit_entry
from backend.application.sales.use_cases._base import SYSTEM_ACTOR, _SalesBaseUseCase
from backend.domain.sales.enums import SaleStatus
from backend.domain.sales.events import SaleEvents, sale_event_payload
from backend.domain.sales.value_objects.sales_audit_entry import SalesAuditEntry
from backend.infrastructure.db.repositories.sales.unit_of_work import SalesUnitOfWork
from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.sales.suspension_sweep")

_DEFAULT_REASON = "Expiración automática por tiempo de suspensión"
SHIFT_CLOSED_REASON = "Expiración automática al cerrar la caja"

#: Vigencia de una venta suspendida (decisión del responsable 2026-11-02).
DEFAULT_MAX_AGE_HOURS = 8

#: Módulo origen con el que la expiración pide a Inventario soltar la reserva.
EXPIRY_SOURCE_MODULE = "sales_suspension_expiry"

#: Qué disparó la expiración (va en `released_by.trigger` de la auditoría).
PERIODIC_TRIGGER = "PERIODIC_SWEEP"
SHIFT_CLOSED_TRIGGER = "CASH_SHIFT_CLOSED"

#: Acción con la que la expiración queda en `audit_logs` (pantalla Auditoría).
AUDIT_SUSPENDED_EXPIRED = "ventas.expirar_suspendida"


@dataclass(frozen=True)
class SuspensionSweepFailure:
    sale_id: str
    reason: str


@dataclass(frozen=True)
class SuspensionSweepResult:
    expired_sale_ids: tuple[str, ...] = ()
    failures: tuple[SuspensionSweepFailure, ...] = ()

    @property
    def expired_count(self) -> int:
        return len(self.expired_sale_ids)


class ExpireSuspendedSalesUseCase(_SalesBaseUseCase):
    """Barrido de sistema: no lleva permiso por cajero.

    Hereda de `_SalesBaseUseCase` sólo por la fontanería —el cliente de
    inventario con su política—, no para añadir una puerta de permisos que este
    barrido no tiene por diseño.
    """

    def execute(self, connection, *, max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
                reason: str = _DEFAULT_REASON) -> int:
        """Cuántas expiró (contrato histórico). El detalle, en `sweep`."""
        return self.sweep(connection, max_age_hours=max_age_hours, reason=reason).expired_count

    def sweep(self, connection, *, max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
              reason: str = _DEFAULT_REASON, suspended_before: str | None = None,
              branch_id: str | None = None,
              suspended_by_user_id: str | None = None,
              trigger: str = PERIODIC_TRIGGER,
              triggered_by_user_id: str | None = None,
              shift_id: str | None = None) -> SuspensionSweepResult:
        """Expira las suspendidas antes del corte. `suspended_before` (ISO)
        manda sobre `max_age_hours`; `branch_id`/`suspended_by_user_id` acotan
        el barrido (cierre de caja de un cajero). `trigger`,
        `triggered_by_user_id` y `shift_id` dicen QUÉ PROCESO liberó (y quién lo
        disparó, si hubo alguien): quedan en la auditoría de cada liberación."""
        cutoff = suspended_before or (
            datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
        ).isoformat(timespec="seconds")
        released_by = {
            "process": EXPIRY_SOURCE_MODULE,
            "trigger": trigger,
            "user_id": triggered_by_user_id,
            "shift_id": shift_id,
        }
        if suspended_before is None:
            released_by["max_age_hours"] = max_age_hours
        with SalesUnitOfWork(connection) as uow:
            candidates = [
                sale.id for sale in uow.sales.list_suspended_before(cutoff)
                if (branch_id is None or sale.branch_id == branch_id)
                and (suspended_by_user_id is None
                     or (sale.suspended_by_user_id or sale.cashier_user_id) == suspended_by_user_id)
            ]
        expired: list[str] = []
        failures: list[SuspensionSweepFailure] = []
        for sale_id in candidates:
            try:
                if self._expire_one(connection, sale_id, reason=reason,
                                    released_by=released_by,
                                    expected_branch_id=branch_id):
                    expired.append(sale_id)
            except Exception as exc:  # noqa: BLE001 - una venta no detiene el barrido
                logger.warning("No se pudo expirar la venta suspendida %s: %s", sale_id, exc)
                failures.append(SuspensionSweepFailure(sale_id, str(exc)))
        return SuspensionSweepResult(tuple(expired), tuple(failures))

    def _expire_one(self, connection, sale_id: str, *, reason: str,
                    released_by: dict | None = None,
                    expected_branch_id: str | None = None) -> bool:
        with SalesUnitOfWork(connection) as uow:
            # Excepción nombrada a la guardia V05 (`_load_sale`): este barrido
            # no tiene sesión ni usuario cuyo alcance consultar (corre en el
            # ciclo periódico o al cerrar caja, en nombre de quien suspendió).
            # El alcance lo da el propio barrido: si se acotó a una sucursal
            # (cierre de caja), la venta recargada debe ser de esa sucursal.
            # Ver tests/architecture/test_sales_single_completion_path.py.
            sale = uow.sales.get(sale_id)
            if sale is None or sale.status is not SaleStatus.SUSPENDED:
                return False   # otra sesión la reanudó o la canceló en medio
            if expected_branch_id is not None and sale.branch_id != expected_branch_id:
                return False   # fuera de la sucursal del barrido: no se toca
            if sale.payments:
                raise RuntimeError(
                    "La venta suspendida tiene pagos registrados: cancélala a mano "
                    "(anula cada pago) en lugar de expirarla")
            actor = sale.suspended_by_user_id or sale.cashier_user_id
            released_by = dict(released_by or {"process": EXPIRY_SOURCE_MODULE,
                                               "trigger": PERIODIC_TRIGGER})
            reservation_id = sale.inventory_reservation_id
            before = {"status": sale.status.value,
                      "inventory_reservation_id": reservation_id,
                      "suspended_by_user_id": sale.suspended_by_user_id,
                      "cashier_user_id": sale.cashier_user_id,
                      "suspended_at": sale.suspended_at}
            sale.cancel(reason)
            if sale.inventory_reservation_id:
                self._expiry_inventory_client(
                    connection, branch_id=sale.branch_id, actor_user_id=actor,
                ).release(sale.inventory_reservation_id, reason="expirada",
                          release_audit={
                              "source_module": EXPIRY_SOURCE_MODULE,
                              "released_by": released_by,
                              "suspended_by_user_id": sale.suspended_by_user_id,
                              "on_behalf_of_user_id": actor,
                              "sale_id": sale.id,
                          })
                sale.inventory_reservation_id = None
            uow.sales.save(sale)
            sweep_operation_id = new_uuid()
            payload = sale_event_payload(
                SaleEvents.CANCELLED, operation_id=sweep_operation_id, entity_id=sale.id,
                branch_id=sale.branch_id, user_id=actor, reason=reason, expired=True,
                released_by=released_by,
                suspended_by_user_id=sale.suspended_by_user_id,
                customer_id=sale.customer_id,
                loyalty_redeemed=str(sale.loyalty_redeemed_amount))
            uow.outbox.enqueue(
                event_id=payload["event_id"], event_name=SaleEvents.CANCELLED,
                payload_json=json.dumps(payload, ensure_ascii=False, default=str),
                operation_id=sweep_operation_id)
            # Auditoría (decisión del responsable 2026-12-09): en `audit_logs`,
            # en la MISMA transacción. Si no se puede escribir, la expiración de
            # esta venta se deshace entera (reserva incluida), se reporta como
            # falla y el siguiente barrido la reintenta: nunca expirada sin fila.
            record_sales_audit_entry(connection, SalesAuditEntry(
                user_id=SYSTEM_ACTOR, operation_id=sweep_operation_id,
                action=AUDIT_SUSPENDED_EXPIRED, branch_id=sale.branch_id,
                sale_id=sale.id, reason=reason, before=before,
                after={"status": sale.status.value,
                       "inventory_reservation_id": None,
                       "released_reservation_id": reservation_id,
                       "trigger": released_by.get("trigger"),
                       "released_by": released_by,
                       "suspended_by_user_id": sale.suspended_by_user_id,
                       "on_behalf_of_user_id": actor}))
        return True

    def _expiry_inventory_client(self, connection, *, branch_id: str, actor_user_id: str):
        """Con política inyectada (pruebas, composición) se usa ésa; si no, la
        concesión de Inventario a la expiración, en nombre de `actor_user_id`."""
        if self._inventory_auth is not None:
            return self._inventory_client(connection, branch_id=branch_id,
                                          actor_user_id=actor_user_id)
        from backend.application.inventory.integration_grants import (
            inventory_integration_policy,
        )
        from backend.infrastructure.integrations.sales_inventory_client import (
            SalesInventoryClient,
        )
        return SalesInventoryClient(
            connection, branch_id=branch_id, actor_user_id=actor_user_id,
            authorization=inventory_integration_policy(EXPIRY_SOURCE_MODULE, actor_user_id))
