# router/diagnostics_router.py — WA-20 (§58 del prompt maestro)
"""
`GET /diagnostics` — métricas numéricas de operación del canal
(`DiagnosticsService`, WA-20), complementando `/health` (WA-4). Protegido
con la misma autenticación interna que `/api/notify/*` (WA-1) — a
diferencia de `/health` (público, consumido por monitoreo externo/`WhatsAppClient.health_check()`),
`/diagnostics` expone volumen operativo/de negocio (conversaciones,
mensajes, colas), así que no es público.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from whatsapp_service.bootstrap.channel_runtime import ChannelRuntime
from whatsapp_service.middleware.service_auth import require_service_auth
from whatsapp_service.webhook.dependencies import get_runtime

router = APIRouter(tags=["diagnostics"], dependencies=[Depends(require_service_auth)])


@router.get("/diagnostics")
async def diagnostics(runtime: ChannelRuntime = Depends(get_runtime)):
    return runtime.composition_root.diagnostics_service.get_metrics()
