"""Despachador local del ``inventory_outbox`` (SDLC-INV-001).

El outbox de Inventario sólo lo leía la replicación central (que nunca toca su
``status``). Aquí se entregan en proceso, en orden, los hechos que tienen un
consumidor local: hoy, la solicitud de asiento de un ajuste y su reverso, que
consume Finanzas. El resto de los eventos del outbox no se tocan.

Cada entrega se confirma en su propia unidad de trabajo. Si el consumidor falla
o no hay suscriptor, la fila queda ``PENDING`` (visible y reintentable): nunca se
da por entregado un hecho financiero que nadie asentó.
"""

from __future__ import annotations

import json
import logging

from backend.domain.inventory.events import InventoryEvents
from backend.infrastructure.db.repositories.inventory.unit_of_work import (
    InventoryUnitOfWork,
)

logger = logging.getLogger("spj.inventory.outbox_dispatcher")

#: Eventos del outbox que se entregan en proceso (todos exigen consumidor).
LOCALLY_DISPATCHED: tuple[str, ...] = (
    InventoryEvents.INVENTORY_ADJUSTMENT_REGISTERED,
    InventoryEvents.INVENTORY_ADJUSTMENT_REVERSED,
)


def dispatch_inventory_outbox(connection, bus, *, limit: int = 200) -> dict:
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table'"
                          " AND name='inventory_outbox'").fetchone() is None:
        return {"pending": 0, "dispatched": 0, "failed": 0}  # base sin Inventario
    with InventoryUnitOfWork(connection) as uow:
        rows = uow.outbox.list_pending_named(LOCALLY_DISPATCHED, limit)
    dispatched = failed = 0
    for row in rows:
        try:
            handled = bus.publish(row["event_name"], json.loads(row["payload_json"]),
                                  strict=True)
            if not handled:
                raise LookupError("sin consumidor registrado")
        except Exception:  # queda pendiente y visible para reintento
            failed += 1
            logger.exception("inventory_outbox: no se pudo despachar %s (%s)", row["id"],
                             row["event_name"])
            continue
        with InventoryUnitOfWork(connection) as uow:
            uow.outbox.mark_dispatched(row["id"])
        dispatched += 1
    return {"pending": len(rows), "dispatched": dispatched, "failed": failed}
