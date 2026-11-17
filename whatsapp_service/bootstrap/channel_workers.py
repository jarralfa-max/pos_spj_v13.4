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
from typing import Optional

logger = logging.getLogger("wa.workers")

OUTBOX_POLL_SECONDS = 15.0
OUTBOX_BATCH_SIZE = 10


class ChannelWorkers:
    def __init__(self, root, *, interval_seconds: float = OUTBOX_POLL_SECONDS,
                 batch_size: int = OUTBOX_BATCH_SIZE) -> None:
        self._root = root
        self._interval = interval_seconds
        self._batch_size = batch_size
        self._task: Optional[asyncio.Task] = None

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
        try:
            return await self._root.outbound_dispatcher.run_once(limit=self._batch_size)
        except Exception as exc:  # noqa: BLE001 - el ciclo debe sobrevivir
            logger.error("Despachador de salida: la pasada falló: %s", exc, exc_info=True)
            return 0

    async def _loop(self) -> None:
        while True:
            await self.run_cycle()
            await asyncio.sleep(self._interval)
