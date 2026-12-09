# messaging/sender.py — Envío de mensajes via WhatsApp Cloud API
"""
Cliente HTTP para enviar mensajes, botones, listas y templates.
Configuración dinámica desde ERP (multi-sucursal) con fallback a .env.

Credenciales: la instancia WHATSAPP de Integraciones (referencia) y el
almacén de secretos (valor); sin instancia, variables .env como respaldo
técnico (SDLC-WA-008: ya no se lee configuraciones.wa_* en claro).
"""
from __future__ import annotations

import httpx
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import List, Dict, Optional, Tuple
from whatsapp_service.phone_number import normalize_to_e164

from whatsapp_service.config.settings import (
    WA_ACCESS_TOKEN, WA_PHONE_NUMBER_ID, ERP_DB_PATH,
    get_wa_api_url, get_meta_access_token, get_meta_phone_number_id,
)
from whatsapp_service.models.message import OutgoingMessage

logger = logging.getLogger("wa.sender")


from whatsapp_service.infrastructure.security.redaction import redact_phone

# -----------------------------------------------------------------------------
#  Utilidades
# -----------------------------------------------------------------------------

def _normalize_phone(phone: str) -> str:
    normalized = normalize_to_e164(phone, default_country="MX")
    if not normalized:
        raise ValueError(f"Número inválido: {phone}")
    return normalized

# -----------------------------------------------------------------------------
#  Configuración dinámica (ERP + .env)
# -----------------------------------------------------------------------------

# SDLC-WA-013: el número que envía sale del registro canónico
# (`whatsapp_channel_numbers`). SDLC-WA-016 (D2 b): el registro ya no es un
# global de módulo; lo fija, por contexto, la dependencia de cada solicitud y
# el ciclo de los workers (`SenderScope.bound()`), con el mismo patrón que
# `replying_from`, que marca por mensaje el número que lo recibió.
_number_registry: ContextVar[Optional[object]] = ContextVar("wa_number_registry", default=None)
_replying_from: ContextVar[Optional[str]] = ContextVar("wa_replying_from", default=None)


class SenderScope:
    """Registro de números con el que salen los envíos de un runtime del canal.

    Viaja en el `ChannelRuntime`; `bound()` lo fija para el contexto actual
    (una solicitud o la tarea de los workers). Dos apps en el mismo proceso
    tienen cada una el suyo y no se pisan."""

    def __init__(self, number_registry) -> None:
        self.number_registry = number_registry

    @contextmanager
    def bound(self):
        token = _number_registry.set(self.number_registry)
        try:
            yield self
        finally:
            _number_registry.reset(token)


@contextmanager
def replying_from(phone_number_id: Optional[str]):
    """Durante el bloque, las respuestas salen por el número que recibió el
    mensaje (la ventana de atención de Meta es de ese número)."""
    token = _replying_from.set(phone_number_id or None)
    try:
        yield
    finally:
        _replying_from.reset(token)


def _account_token(secret_reference_id: str) -> str:
    """Token de la cuenta del número, leído del almacén de secretos."""
    from whatsapp_service.config.settings import get_secret_store
    return get_secret_store().get_secret(secret_reference_id) or ""


def _registered_sender(sucursal_id: Optional[str]):
    registry = _number_registry.get()
    if registry is None:
        return None
    inbound = _replying_from.get()
    if inbound:
        number = registry.get(inbound)
        if number is not None:
            return number
    if sucursal_id:
        return registry.get_for_sucursal(str(sucursal_id))
    return None


def _get_whatsapp_config(sucursal_id: Optional[str] = None) -> Tuple[str, str]:
    """Número registrado (el que recibió el mensaje, o el de la sucursal) con el
    token de su cuenta; si no hay número dado de alta, el de la integración.
    Read failures never fall back to stale tokens."""
    number = _registered_sender(sucursal_id)
    if number is not None:
        token = (_account_token(number.secret_reference_id) if number.secret_reference_id
                 else get_meta_access_token())
        phone_id = number.phone_number_id
    else:
        token = get_meta_access_token()
        phone_id = get_meta_phone_number_id()
    if not token or not phone_id:
        raise ValueError("WhatsApp integration credentials are not configured")
    return token, phone_id


def _build_headers(token: str) -> dict:
    """Construye headers de autorización para la API de WhatsApp."""
    if not token:
        raise ValueError("Token de WhatsApp vacío")
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }


async def _post_message(url: str, payload: dict, headers: dict, *, timeout: int = 10) -> dict:
    """POST de bajo nivel a la Graph API — retorna un dict normalizado
    `{"ok", "status_code", "provider_message_id", "error", "raw"}`.

    Único punto que realmente llama a `httpx` contra la Graph API para
    ENVIAR un mensaje (§2/§81 del prompt maestro: "un solo sender"). Tanto
    las funciones públicas de este módulo (`send_message`/`send_template`,
    en uso real por flows/) como `MetaCloudApiWhatsAppGateway` (WA-5) pasan
    por aquí — ninguna de las dos reimplementa la llamada HTTP por su
    cuenta. Extraído en WA-5 de lo que antes era código duplicado inline en
    `send_message` y `send_template`.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)
    except httpx.TimeoutException:
        return {
            "ok": False, "status_code": None, "provider_message_id": None,
            "error": "timeout", "raw": None,
        }
    except Exception as exc:
        return {
            "ok": False, "status_code": None, "provider_message_id": None,
            "error": str(exc), "raw": None,
        }

    if resp.status_code == 200:
        try:
            data = resp.json()
        except Exception:
            data = None
        provider_message_id = None
        if data:
            messages = data.get("messages") or []
            if messages:
                provider_message_id = messages[0].get("id")
        return {
            "ok": True, "status_code": 200, "provider_message_id": provider_message_id,
            "error": None, "raw": data,
        }

    return {
        "ok": False, "status_code": resp.status_code, "provider_message_id": None,
        "error": resp.text[:500], "raw": None,
    }


# -----------------------------------------------------------------------------
#  Consentimiento (CRM-31) — honra un opt-out explícito antes de enviar
# -----------------------------------------------------------------------------

def _is_whatsapp_opted_out(phone: str) -> bool:
    """True solo si el Customer Master tiene un registro de consentimiento
    WHATSAPP explícitamente WITHDRAWN para este teléfono. Nunca bloquea por
    AUSENCIA de registro — "no inferir consentimiento por tener teléfono"
    (§44) aplica en ambos sentidos: ni se infiere otorgado ni se infiere
    retirado. Hoy no existe ningún productor de estos registros en el
    sistema (el dominio de consentimiento fue construido en CRM-9 pero
    nunca conectado a un flujo real), así que en la práctica esto siempre
    retorna False hasta que exista un flujo de captura de opt-out — pero
    deja el gate real, no decorativo, listo para el día en que exista uno.

    Defensivo por diseño (mismo criterio que
    `ERPBridge._bridge_customer_to_crm`): cualquier fallo — cliente no
    encontrado, paquete del ERP no importable, DB no disponible — degrada
    a "no retirado", nunca bloquea un envío por una falla de plomería.
    """
    erp = None
    try:
        from whatsapp_service.erp.bridge import ERPBridge
        erp = ERPBridge(ERP_DB_PATH)
        cliente = erp.find_cliente_by_phone(phone)
        legacy_id = cliente.get("id") if cliente else None
        if not legacy_id:
            return False

        # SDLC-WA-034: sólo LECTURA. Antes `ResolveLegacyCustomerUseCase` creaba
        # la fila puente en `customers` en cada envío; sin puente no puede haber
        # consentimiento registrado.
        row = erp.db.execute(
            "SELECT cc.status FROM customer_consents cc"
            " JOIN customers c ON c.id = cc.customer_id"
            " WHERE c.legacy_customer_id=? AND cc.consent_type='WHATSAPP'"
            " ORDER BY cc.created_at DESC LIMIT 1",
            (str(legacy_id),),
        ).fetchone()
        return bool(row and row[0] == "WITHDRAWN")
    except Exception as exc:
        logger.debug("Chequeo de consentimiento WhatsApp falló (envío continúa): %s", exc)
        return False
    finally:
        # SDLC-WA-035: antes cada envío abría una conexión del bridge y no la cerraba.
        if erp is not None:
            erp.close()


def _marketing_allowed(phone: str) -> bool:
    """SDLC-WA-035: el marketing sólo sale con consentimiento MARKETING vigente
    (lo responde el ERP). Cualquier error, o no saberlo, NO envía: falla cerrado."""
    erp = None
    try:
        from whatsapp_service.erp.bridge import ERPBridge
        erp = ERPBridge(ERP_DB_PATH)
        estado = erp.estado_promociones(phone)
        return bool(estado and estado.get("marketing_permitido") is True)
    except Exception as exc:
        logger.warning("Consentimiento de marketing no verificable; no se envía: %s", exc)
        return False
    finally:
        if erp is not None:
            erp.close()


def _blocked_by_consent(phone: str, category: str) -> bool:
    if str(category or "").upper() != "TRANSACTIONAL":
        return not _marketing_allowed(phone)
    return _is_whatsapp_opted_out(phone)


def _with_marketing_opt_out(msg: OutgoingMessage) -> OutgoingMessage:
    """SDLC-WA-035 (fase C): todo mensaje de MARKETING lleva el botón «No más
    promociones» (id ``promo_baja``); un texto simple se vuelve mensaje con botón y
    una lista gana una fila. Si no cabe, ``OptOutButtonDoesNotFit`` (ValueError) y
    no se envía. Los transaccionales no cambian."""
    if str(msg.category or "").upper() == "TRANSACTIONAL":
        return msg
    from dataclasses import replace
    from whatsapp_service.domain.whatsapp.marketing_consent import (
        with_opt_out_button, with_opt_out_row,
    )
    if msg.list_sections and not msg.buttons:
        return replace(msg, list_sections=with_opt_out_row(msg.list_sections))
    return replace(msg, buttons=with_opt_out_button(msg.buttons))


# -----------------------------------------------------------------------------
#  Funciones públicas de envío
# -----------------------------------------------------------------------------

async def send_message(msg: OutgoingMessage, sucursal_id: Optional[int] = None) -> bool:
    """
    Envía un mensaje de WhatsApp (texto, botones o lista).
    - msg: modelo OutgoingMessage
    - sucursal_id: opcional, si no se especifica se usa la primera sucursal activa
    """
    try:
        if _blocked_by_consent(msg.to, msg.category):
            logger.warning("Envío %s bloqueado por consentimiento (CRM-31/SDLC-WA-035)",
                           msg.category)
            return False

        msg = _with_marketing_opt_out(msg)
        token, phone_id = _get_whatsapp_config(sucursal_id)

        if msg.buttons:
            payload = _build_buttons(msg)
        elif msg.list_sections:
            payload = _build_list(msg)
        else:
            payload = _build_text(msg)

        url = get_wa_api_url(phone_id)
        headers = _build_headers(token)

        result = await _post_message(url, payload, headers)

        if result["ok"]:
            logger.info("Mensaje enviado a %s (sucursal=%s)", redact_phone(_normalize_phone(msg.to)), sucursal_id)
            return True
        else:
            logger.error("Error enviando a %s: %s %s",
                         redact_phone(_normalize_phone(msg.to)), result["status_code"], result["error"])
            return False

    except ValueError as ve:
        logger.error("Error de configuración o formato: %s", ve)
        return False
    except Exception as e:
        # WA-5: httpx.TimeoutException ya no puede llegar aquí — _post_message
        # la captura y la normaliza a result["ok"]=False, manejado arriba.
        logger.error("send_message exception: %s", e, exc_info=True)
        return False


async def send_text(to: str, text: str, sucursal_id: Optional[int] = None,
                    category: str = "TRANSACTIONAL") -> bool:
    """Shortcut para enviar texto simple."""
    return await send_message(OutgoingMessage(to=to, text=text, category=category),
                              sucursal_id=sucursal_id)


async def send_buttons(to: str, body: str,
                       buttons: List[Dict[str, str]],
                       header: str = "", footer: str = "",
                       sucursal_id: Optional[int] = None,
                       category: str = "TRANSACTIONAL") -> bool:
    """Shortcut para enviar botones (máx 3)."""
    return await send_message(OutgoingMessage(
        to=to, text=body, buttons=buttons[:3],
        header=header, footer=footer, category=category), sucursal_id=sucursal_id)


async def send_list(to: str, body: str,
                    sections: List[Dict],
                    button_text: str = "Ver opciones",
                    header: str = "", footer: str = "",
                    sucursal_id: Optional[int] = None) -> bool:
    """Shortcut para enviar lista interactiva (máx 10 items por sección)."""
    return await send_message(OutgoingMessage(
        to=to, text=body, list_sections=sections,
        list_button_text=button_text, header=header, footer=footer), sucursal_id=sucursal_id)


async def send_template(to: str, template_name: str,
                        language: str = "es_MX",
                        components: List[Dict] = None,
                        sucursal_id: Optional[int] = None,
                        category: str = "TRANSACTIONAL") -> bool:
    """
    Envía un template pre-aprobado (para mensajes fuera de ventana 24h).
    """
    try:
        to = _normalize_phone(to)
        if _blocked_by_consent(to, category):
            logger.warning("Template %s bloqueado por consentimiento (CRM-31/SDLC-WA-035)",
                           category)
            return False

        token, phone_id = _get_whatsapp_config(sucursal_id)

        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language},
            }
        }
        if components:
            payload["template"]["components"] = components

        url = get_wa_api_url(phone_id)
        headers = _build_headers(token)

        result = await _post_message(url, payload, headers)

        if result["ok"]:
            logger.info("Template '%s' enviado a %s (sucursal=%s)", template_name, redact_phone(to), sucursal_id)
            return True
        else:
            logger.error("Error enviando template a %s: %s %s",
                         redact_phone(to), result["status_code"], result["error"])
            return False

    except ValueError as ve:
        logger.error("Error de configuración en send_template: %s", ve)
        return False
    except Exception as e:
        # WA-5: httpx.TimeoutException ya no puede llegar aquí — _post_message
        # la captura y la normaliza a result["ok"]=False, manejado arriba.
        logger.error("send_template exception: %s", e, exc_info=True)
        return False


# -----------------------------------------------------------------------------
#  Payload builders (normalizan el número dentro de cada uno)
# -----------------------------------------------------------------------------

def _build_text(msg: OutgoingMessage) -> dict:
    return {
        "messaging_product": "whatsapp",
        "to": _normalize_phone(msg.to),
        "type": "text",
        "text": {"body": msg.text},
    }


def _build_buttons(msg: OutgoingMessage) -> dict:
    """Construye payload de botones interactivos (máx 3)."""
    to_norm = _normalize_phone(msg.to)
    action_buttons = []
    for btn in msg.buttons[:3]:
        action_buttons.append({
            "type": "reply",
            "reply": {
                "id": btn["id"],
                "title": btn["title"][:20],
            }
        })

    body = {
        "messaging_product": "whatsapp",
        "to": to_norm,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": msg.text},
            "action": {"buttons": action_buttons},
        }
    }
    if msg.header:
        body["interactive"]["header"] = {"type": "text", "text": msg.header}
    if msg.footer:
        body["interactive"]["footer"] = {"text": msg.footer}
    return body


def _build_list(msg: OutgoingMessage) -> dict:
    """Construye payload de lista interactiva."""
    return {
        "messaging_product": "whatsapp",
        "to": _normalize_phone(msg.to),
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": msg.text},
            "action": {
                "button": msg.list_button_text or "Ver opciones",
                "sections": msg.list_sections or [],
            },
        },
    }
