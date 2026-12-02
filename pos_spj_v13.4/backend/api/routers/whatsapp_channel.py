"""Rutas del canal WhatsApp hacia el ERP (SDLC-WA-003, firmadas por SDLC-WA-009).

Cada solicitud se autentica con la identidad de servicio del canal (firma HMAC,
`kid`, nonce persistente). Sin firma válida: 401. Sin flujo configurado: 503.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, status

router = APIRouter(prefix="/v1", tags=["whatsapp-channel"])


def channel_workflow(request: Request):
    value = getattr(request.app.state, "whatsapp_channel_workflow", None)
    if value is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Canal WhatsApp no configurado en el ERP")
    return value


async def channel_actor(request: Request, workflow=Depends(channel_workflow)):
    from backend.security.service_identity import ServiceAuthenticationError

    body = await request.body()
    # La ruta tal como viajó (sin decodificar), igual que la firma el canal.
    raw = request.scope.get("raw_path") or request.url.path.encode()
    query = request.scope.get("query_string") or b""
    path = raw.decode("latin-1") + (f"?{query.decode('latin-1')}" if query else "")
    try:
        return workflow.authenticate(method=request.method, path=path,
                                     headers=request.headers, body=body)
    except ServiceAuthenticationError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, exc.code) from None


async def _json(request: Request) -> dict:
    try:
        data = json.loads((await request.body()) or b"{}")
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "JSON inválido") from None
    if not isinstance(data, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Se esperaba un objeto JSON")
    return data


def _run(operacion):
    from backend.application.whatsapp_channel.workflow import (
        ChannelOperationRejected,
        ChannelRequestError,
    )
    try:
        return operacion()
    except ChannelRequestError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    except ChannelOperationRejected as exc:
        codigo = {"PERMISSION_DENIED": status.HTTP_403_FORBIDDEN,
                  "NOT_FOUND": status.HTTP_404_NOT_FOUND}.get(
                      exc.code, status.HTTP_422_UNPROCESSABLE_ENTITY)
        raise HTTPException(codigo, {"code": exc.code, "message": exc.message}) from None


@router.get("/clientes/aviso-privacidad")
async def privacy_notice(actor=Depends(channel_actor),
                         workflow=Depends(channel_workflow)) -> dict:
    """SDLC-WA-034: el aviso simplificado vigente (versión, vigencia, texto)."""
    return _run(workflow.privacy_notice)


@router.post("/clientes/registro")
async def register_customer(request: Request, actor=Depends(channel_actor),
                            workflow=Depends(channel_workflow)) -> dict:
    """SDLC-WA-034: alta con el aviso aceptado; sin aceptación no se guarda nada."""
    payload = await _json(request)
    return _run(lambda: workflow.register_customer(actor, payload))


@router.post("/clientes/promociones/baja")
async def marketing_opt_out(request: Request, actor=Depends(channel_actor),
                            workflow=Depends(channel_workflow)) -> dict:
    """SDLC-WA-035: baja sólo de marketing (palabra exacta o botón)."""
    payload = await _json(request)
    return _run(lambda: workflow.marketing_opt_out(actor, payload))


@router.post("/clientes/promociones/alta")
async def marketing_opt_in(request: Request, actor=Depends(channel_actor),
                           workflow=Depends(channel_workflow)) -> dict:
    """SDLC-WA-035: «ALTA» / «QUIERO PROMOCIONES»."""
    payload = await _json(request)
    return _run(lambda: workflow.marketing_opt_in(actor, payload))


@router.get("/clientes/promociones/estado")
async def marketing_status(telefono: str = "", actor=Depends(channel_actor),
                           workflow=Depends(channel_workflow)) -> dict:
    """SDLC-WA-035: el canal pregunta antes de enviar marketing."""
    return _run(lambda: workflow.marketing_status(telefono))


@router.post("/pedidos")
async def create_order(request: Request, actor=Depends(channel_actor),
                       workflow=Depends(channel_workflow)) -> dict:
    payload = await _json(request)
    return _run(lambda: workflow.create_order(actor, payload))


@router.post("/pedidos/ajuste-peso/respuesta")
async def respond_weight_adjustment(request: Request, actor=Depends(channel_actor),
                                    workflow=Depends(channel_workflow)) -> dict:
    """SDLC-WA-029: «acepto»/«rechazo» del cliente a un ajuste de peso."""
    payload = await _json(request)
    return _run(lambda: workflow.respond_weight_adjustment(actor, payload))


@router.post("/cotizaciones")
async def create_quote(request: Request, actor=Depends(channel_actor),
                       workflow=Depends(channel_workflow)) -> dict:
    payload = await _json(request)
    return _run(lambda: workflow.create_quote(actor, payload))
