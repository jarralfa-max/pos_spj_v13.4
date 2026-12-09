"""Raíz de composición de las integraciones de Ventas (Fase 6, 2026-09-18).

MEDIDO: `SaleCompletedHandler` (ingreso, IVA, descuento, efectivo/tarjeta/
crédito, CxC y costo de venta) estaba completo y NADIE lo registraba, y
`sales_outbox` no tenía despachador: una venta completada no llegaba nunca a
contabilidad. `wire_sales` lo suscribe; `dispatch_sales_outbox` entrega lo
pendiente.
"""

from __future__ import annotations

import json
import logging

from backend.application.sales.integrations.finance_translator import (
    sale_completed_to_finance,
    sale_returned_to_finance,
    sale_reversed_to_finance,
)

logger = logging.getLogger("spj.sales.wiring")

SALE_COMPLETED = "SALE_COMPLETED"
SALE_RETURNED = "SALE_RETURNED"
SALE_REVERSED = "SALE_REVERSED"
SALE_CANCELLED = "SALE_CANCELLED"

#: Eventos con impacto financiero o de puntos: sin un consumidor que los
#: atienda NO se marcan despachados. Si el cableado de arranque fallara, el bus
#: los entregaría a nadie y la venta no llegaría nunca a contabilidad (ni el
#: canje de una venta cancelada volvería al cliente).
REQUIRES_CONSUMER = frozenset({SALE_COMPLETED, SALE_RETURNED, SALE_REVERSED, SALE_CANCELLED})


def wire_sales(bus, connection) -> dict:
    """Suscribe los consumidores de Finanzas de la venta, su devolución parcial
    y su reverso. Hasta el 2026-10-02 sólo había el de la venta: una devolución
    no tocaba la contabilidad y `SaleReversedHandler` existía sin suscriptor."""
    from backend.application.event_handlers.finance.sale_completed_handler import (
        SaleCompletedHandler,
    )
    from backend.application.event_handlers.finance.sale_returned_handler import (
        SaleReturnedHandler,
    )
    from backend.application.event_handlers.finance.sale_reversed_handler import (
        SaleReversedHandler,
    )
    consumidores = (
        (SALE_COMPLETED, SaleCompletedHandler(connection), sale_completed_to_finance),
        (SALE_RETURNED, SaleReturnedHandler(connection), sale_returned_to_finance),
        (SALE_REVERSED, SaleReversedHandler(connection), sale_reversed_to_finance),
    )

    from backend.application.loyalty.integrations.sales_events import SaleLoyaltyEventHandlers

    fidelidad = SaleLoyaltyEventHandlers(connection)
    # Puntos por compra (2026-10-02): Fidelidad acredita al completar y retira
    # al devolver/reversar. Prioridad menor que Finanzas (§EventBus: 10).
    puntos = (
        (SALE_COMPLETED, fidelidad.on_sale_completed),
        (SALE_RETURNED, fidelidad.on_sale_returned),
        (SALE_REVERSED, fidelidad.on_sale_reversed),
        # El canje se descuenta antes de cobrar: cancelar lo devuelve.
        (SALE_CANCELLED, fidelidad.on_sale_cancelled),
    )

    subscribe = getattr(bus, "subscribe", None)
    if subscribe is None:
        raise RuntimeError("El bus no expone subscribe()")
    suscritos = []
    for evento, manejador in puntos:
        try:
            subscribe(evento, manejador, priority=10, label=f"sales_loyalty_{evento.lower()}")
        except TypeError:
            subscribe(evento, manejador)
        suscritos.append(f"out:{evento}->loyalty")
    for evento, manejador, traducir in consumidores:
        def _a_finanzas(envelope: dict, _m=manejador, _t=traducir) -> None:
            _m.handle(_t(envelope))
        try:
            subscribe(evento, _a_finanzas, priority=50, label=f"sales_finance_{evento.lower()}")
        except TypeError:
            subscribe(evento, _a_finanzas)
        suscritos.append(f"out:{evento}->finance")
    # SDLC-SALES-004: al cerrar la caja expiran las suspendidas de ese cajero.
    # Nunca propaga: el cierre de caja (Finanzas, asistencia) no se detiene por
    # Ventas; lo que quede suspendido lo recoge el barrido de 8 h.
    def _al_cerrar_caja(envelope: dict) -> None:
        try:
            on_cash_shift_closed(connection, envelope)
        except Exception:  # noqa: BLE001
            logger.exception("No se pudieron expirar las suspendidas al cerrar la caja")
    try:
        subscribe(CASH_SHIFT_CLOSED, _al_cerrar_caja, priority=80,
                  label="sales_expire_suspended_on_shift_close")
    except TypeError:
        subscribe(CASH_SHIFT_CLOSED, _al_cerrar_caja)
    suscritos.append(f"in:{CASH_SHIFT_CLOSED}->sales")
    return {"subscribed": suscritos, "count": len(suscritos)}


CASH_SHIFT_CLOSED = "CASH_SHIFT_CLOSED"


def on_cash_shift_closed(connection, envelope: dict) -> int:
    """SDLC-SALES-004 («vigencia → al cerrar caja u 8 h»): el cierre de caja
    expira las ventas que ESE cajero dejó suspendidas en esa sucursal antes del
    cierre. Acepta el sobre canónico de Caja (datos en `payload`) y el plano.
    Devuelve cuántas expiró; sin cajero o sucursal no barre nada."""
    from backend.application.sales.use_cases.suspension_sweep_use_cases import (
        SHIFT_CLOSED_REASON,
        SHIFT_CLOSED_TRIGGER,
        ExpireSuspendedSalesUseCase,
    )
    envelope = envelope or {}
    inner = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}

    def pick(key):
        for source in (inner, envelope):
            value = source.get(key)
            if value not in (None, ""):
                return str(value)
        return None

    cashier = pick("cashier_user_id")
    branch = pick("branch_id")
    if not cashier or not branch:
        logger.warning("CASH_SHIFT_CLOSED sin cajero o sucursal: no se expiran suspendidas")
        return 0
    from datetime import datetime, timezone
    closed_at = (pick("closed_at") or pick("timestamp")
                 or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    # Auditoría (decisión 2026-12-08): quién cerró el turno —el operador del
    # Corte Z, `user_id` del sobre de Caja— y qué turno; el que suspendió lo
    # pone el barrido por venta.
    closed_by = str(envelope.get("user_id") or inner.get("actor_user_id") or "") or None
    shift_id = pick("shift_id") or (str(envelope.get("entity_id") or "") or None)
    result = ExpireSuspendedSalesUseCase().sweep(
        connection, reason=SHIFT_CLOSED_REASON, suspended_before=closed_at,
        branch_id=branch, suspended_by_user_id=cashier,
        trigger=SHIFT_CLOSED_TRIGGER, triggered_by_user_id=closed_by, shift_id=shift_id)
    for failure in result.failures:
        logger.warning("Cierre de caja: venta suspendida %s sin expirar: %s",
                       failure.sale_id, failure.reason)
    return result.expired_count


#: SDLC-SALES-003: tras tantos intentos fallidos el evento pasa a DEAD_LETTER:
#: sigue visible (`sales_outbox_health`) con su último error, pero deja de
#: reintentarse en cada operación del POS. Mismo valor que `cash_outbox`.
MAX_ATTEMPTS = 10


def dispatch_sales_outbox(connection, bus, *, limit: int = 500) -> dict:
    """Publica los eventos PENDIENTES de `sales_outbox`, en orden.

    Estricto: si un suscriptor falla, el evento queda PENDIENTE con su intento
    y su error registrados, y se reintenta en el siguiente despacho (los
    manejadores de Finanzas son idempotentes por `event_id`); tras
    `MAX_ATTEMPTS` pasa a DEAD_LETTER. El bus en modo normal traga el error y
    el evento se marcaría despachado sin haber llegado a contabilidad.
    """
    from backend.infrastructure.db.repositories.sales.outbox_repository import (
        SalesOutboxRepository,
    )
    outbox = SalesOutboxRepository(connection)
    pendientes = outbox.list_pending(limit=limit)
    despachados = fallidos = sin_consumidor = 0
    for fila in pendientes:
        try:
            sobre = json.loads(fila["payload_json"])
            if not isinstance(sobre, dict):
                raise ValueError("el payload del outbox debe ser un objeto JSON")
            atendidos = bus.publish(fila["event_name"], sobre, strict=True)
            if fila["event_name"] in REQUIRES_CONSUMER and not atendidos:
                sin_consumidor += 1
                logger.error("sales outbox: %s sin consumidor; queda pendiente",
                             fila["event_name"])
                continue
            outbox.mark_dispatched(fila["id"])
            # Uno a uno: si el siguiente falla y su manejador revierte la
            # conexión, no se lleva de paso lo ya despachado.
            connection.commit()
            despachados += 1
        except Exception as exc:  # noqa: BLE001 - se registra y se reintenta
            fallidos += 1
            logger.exception("sales outbox: no se pudo despachar %s (%s)",
                             fila.get("id"), fila.get("event_name"))
            try:
                connection.rollback()
                outbox.mark_attempt_failed(
                    fila["id"], error=f"{type(exc).__name__}: {exc}",
                    dead=int(fila.get("attempt_count") or 0) + 1 >= MAX_ATTEMPTS)
                connection.commit()
            except Exception:  # noqa: BLE001
                logger.exception("sales outbox: no se pudo registrar el fallo de %s",
                                 fila.get("id"))
    return {"pending": len(pendientes), "dispatched": despachados, "failed": fallidos,
            "without_consumer": sin_consumidor}


def sales_outbox_health(connection, *, limit: int = 50) -> dict:
    """Salud del outbox de ventas (SDLC-SALES-003): cuántos eventos esperan,
    cuántos agotaron sus reintentos y el detalle (evento, intentos, último
    error) de estos últimos — las ventas que no llegaron al mayor."""
    from backend.infrastructure.db.repositories.sales.outbox_repository import (
        SalesOutboxRepository,
    )
    return SalesOutboxRepository(connection).health(limit=limit)
