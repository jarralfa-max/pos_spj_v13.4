# bootstrap/channel_workers.py — SDLC-WA-006
"""
Trabajadores de fondo del canal, atados al ciclo de vida del servicio.

Hoy corre uno: el `OutboundDispatcher`, que drena `whatsapp_outbox` y
reintenta los envíos fallidos con su espera creciente. Antes nadie llamaba a
`run_once()`, así que un envío que fallaba quedaba PENDING para siempre.

El `InboxWorker` NO se arranca: su manejador por defecto marca el trabajo
como completo sin procesarlo, y el webhook vivo no escribe `whatsapp_inbox`
(el corte al pipeline canónico es SDLC-WA-019). Arrancarlo sólo serviría
para perder trabajos en silencio el día que alguien los encole.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import nullcontext
from typing import Optional

logger = logging.getLogger("wa.workers")

OUTBOX_POLL_SECONDS = 15
OUTBOX_BATCH_SIZE = 10
#: SDLC-WA-011: la purga de mensajes vencidos corre al arrancar y una vez al día.
RETENTION_INTERVAL_SECONDS = 24 * 60 * 60


class ChannelWorkers:
    """Recibe sus dependencias explícitas (SDLC-WA-016), no el CompositionRoot.

    `inbox_worker` se guarda para diagnóstico pero no se arranca (ver arriba).
    `sender` es el `SenderScope` del runtime: cada pasada lo fija para que los
    envíos salgan por el registro de números de ESTA app (D2 b)."""

    def __init__(self, *, dispatcher, inbox_worker=None, sender=None,
                 interval_seconds=OUTBOX_POLL_SECONDS,
                 batch_size: int = OUTBOX_BATCH_SIZE,
                 retention=None,
                 retention_interval_seconds=RETENTION_INTERVAL_SECONDS) -> None:
        self._dispatcher = dispatcher
        self.inbox_worker = inbox_worker
        self._sender = sender
        self._interval = interval_seconds
        self._batch_size = batch_size
        self._task: Optional[asyncio.Task] = None
        # SDLC-WA-011: purga programada de mensajes vencidos.
        self._retention = retention
        self._retention_interval = retention_interval_seconds
        self._last_retention: Optional[int] = None  # time.monotonic_ns()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self.running:
            return
        self._task = asyncio.get_running_loop().create_task(
            self._loop(), name="wa_outbound_dispatcher")
        logger.info("Despachador de salida iniciado (cada %ss)", self._interval)

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        logger.info("Despachador de salida detenido")

    async def run_cycle(self) -> int:
        """Una pasada. Un error no detiene el ciclo: se registra y se reintenta."""
        self._run_retention_if_due()
        scope = self._sender.bound() if self._sender is not None else nullcontext()
        try:
            with scope:
                return await self._dispatcher.run_once(limit=self._batch_size)
        except Exception as exc:  # noqa: BLE001 - el ciclo debe sobrevivir
            logger.error("Despachador de salida: la pasada falló: %s", exc, exc_info=True)
            return 0

    def _run_retention_if_due(self) -> None:
        if self._retention is None:
            return
        now = time.monotonic_ns()
        interval_ns = int(self._retention_interval) * 1_000_000_000
        if self._last_retention is not None and now - self._last_retention < interval_ns:
            return
        self._last_retention = now
        try:
            self._retention.purge()
        except Exception as exc:  # noqa: BLE001 - el ciclo debe sobrevivir
            logger.error("Purga de retención del canal falló: %s", exc, exc_info=True)

    async def _loop(self) -> None:
        while True:
            await self.run_cycle()
            await asyncio.sleep(self._interval)
