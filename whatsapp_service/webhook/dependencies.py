# webhook/dependencies.py — SDLC-WA-016
"""
Dependencias de FastAPI que entregan a las rutas el runtime del canal de SU
app (`request.app.state.runtime`), en lugar de los globals de módulo que
antes llenaban `init_webhook`/`init_mp_webhook`/`set_number_registry`.

- Sin runtime (solicitud antes de terminar el arranque, o una app de prueba
  sin lifespan) la ruta responde 503 `{"status": "UNKNOWN"}`, nunca un
  `AttributeError` ni un 500.
- `bind_sender` fija, durante la solicitud, el registro de números con el que
  salen los envíos (D2 b): es una dependencia `async` para que el
  `ContextVar` quede en el contexto de la tarea que ejecuta la ruta.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from whatsapp_service.bootstrap.channel_runtime import ChannelRuntime

RUNTIME_UNAVAILABLE_BODY = {"status": "UNKNOWN"}


class RuntimeUnavailable(HTTPException):
    """503 cuando la app todavía no tiene runtime. La fábrica registra un
    manejador que responde exactamente `{"status": "UNKNOWN"}`; en una app sin
    ese manejador FastAPI lo trata como cualquier `HTTPException` (503)."""

    def __init__(self) -> None:
        super().__init__(status_code=503, detail=dict(RUNTIME_UNAVAILABLE_BODY))


async def runtime_unavailable_handler(_request: Request, _exc: RuntimeUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content=dict(RUNTIME_UNAVAILABLE_BODY))


def get_runtime(request: Request) -> ChannelRuntime:
    runtime = getattr(request.app.state, "runtime", None)
    if runtime is None:
        raise RuntimeUnavailable()
    return runtime


async def bind_sender(runtime: ChannelRuntime = Depends(get_runtime)):
    """Durante la solicitud, los envíos salen por el registro de números de
    este runtime."""
    if runtime.sender is None:
        yield runtime
        return
    with runtime.sender.bound():
        yield runtime


def get_message_router(runtime: ChannelRuntime = Depends(get_runtime)):
    return runtime.message_router


def get_erp(runtime: ChannelRuntime = Depends(get_runtime)):
    return runtime.erp


def get_events(runtime: ChannelRuntime = Depends(get_runtime)):
    return runtime.events


def get_store(runtime: ChannelRuntime = Depends(get_runtime)):
    return runtime.store
