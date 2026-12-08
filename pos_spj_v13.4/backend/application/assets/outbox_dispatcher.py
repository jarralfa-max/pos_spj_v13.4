"""Despachador del ``asset_outbox`` (SDLC-ASSET-011).

Los casos de uso encolan sus eventos en la misma transacción que la mutación y,
tras el commit, piden una pasada de este despachador. El arranque y el ciclo
periódico del shell vuelven a pasar (lo que quedó pendiente si la app se cerró
entre el commit y la entrega).

Un evento que no tiene suscriptor se da por entregado, salvo los de
``REQUIRES_CONSUMER``: esos quedan FALLIDOS y visibles. Tras ``MAX_ATTEMPTS``
un evento pasa a DEAD_LETTER con su último error (no repetir SDLC-SALES-003).
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("spj.assets.outbox_dispatcher")

#: Eventos que DEBEN tener consumidor para darse por entregados. Hoy ninguno:
#: Activos no tiene consumidores en otros contextos todavía.
REQUIRES_CONSUMER: frozenset[str] = frozenset()
MAX_ATTEMPTS = 10


def dispatch_asset_outbox(repository, bus, *, limit: int = 200,
                          requires_consumer: frozenset[str] = REQUIRES_CONSUMER) -> dict:
    """``repository``: ``SqliteAssetOutboxRepository`` (o equivalente)."""
    rows = repository.deliverable(max_attempts=MAX_ATTEMPTS, limit=limit)
    dispatched = failed = 0
    for row in rows:
        try:
            handled = bus.publish(row["event_name"], json.loads(row["payload_json"]),
                                  strict=True)
            if row["event_name"] in requires_consumer and not handled:
                raise LookupError("sin consumidor registrado")
        except Exception as exc:  # queda FALLIDO y visible para reintento
            failed += 1
            logger.exception("asset_outbox: no se pudo despachar %s (%s)", row["id"],
                             row["event_name"])
            repository.mark_failed(row["id"], f"{type(exc).__name__}: {exc}",
                                   dead=row["attempts"] + 1 >= MAX_ATTEMPTS)
            continue
        repository.mark_dispatched(row["id"])
        dispatched += 1
    return {"pending": len(rows), "dispatched": dispatched, "failed": failed}


def drain_asset_outbox(connection, bus=None) -> dict:
    """Una pasada sobre la base viva. La usan los casos de uso (post-commit), el
    arranque y el ciclo de fondo del shell. Sin la tabla (base sin la 495) no hace nada."""
    from backend.infrastructure.db.repositories.assets.operations_repositories import (
        SqliteAssetOutboxRepository,
    )

    if bus is None:
        from backend.shared.events.application_bus import get_bus
        bus = get_bus()
    try:
        return dispatch_asset_outbox(SqliteAssetOutboxRepository(connection), bus)
    except Exception as exc:
        if "no such table" in str(exc):
            return {"pending": 0, "dispatched": 0, "failed": 0}
        raise
