# flows/registro_flow.py — Registro de cliente con aviso de privacidad (SDLC-WA-034)
"""
Cuando un número desconocido escribe, primero se le muestra el aviso de privacidad
simplificado vigente (`AP-WA-v1`, con la razón social y el enlace al integral que
configura la empresa) con el botón «Acepto».

* Acepta → pide nombre y dirección y el ERP lo registra con el caso de uso de
  Clientes, guarda la versión aceptada en su consentimiento `PRIVACY_NOTICE` y
  vincula su número.
* No acepta (o el aviso no está configurado) → sigue pidiendo como NO registrado:
  sus datos no se guardan en Clientes.

El canal ya no inserta clientes por su cuenta (antes `create_cliente_minimo` daba de
alta sin aviso ni consentimiento).
"""
from __future__ import annotations

import logging
import unicodedata

from whatsapp_service.models.context import ConversationContext, FlowState
from whatsapp_service.parser.intent_parser import ParsedIntent
from whatsapp_service.flows.base_flow import BaseFlow, FlowResult
from whatsapp_service.erp.events import WA_CLIENTE_REGISTRADO
from whatsapp_service.messaging.sender import send_text, send_buttons
from whatsapp_service.messaging import interactive

logger = logging.getLogger("wa.registro")

BOTON_ACEPTO = "aviso_acepto"
BOTON_NO_ACEPTO = "aviso_no_acepto"
_OMITIR = {"omitir", "ninguna", "no", "recojo", "recoger"}


def _normalizar(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto or "")
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).lower().split())


class RegistroFlow(BaseFlow):

    async def handle(self, ctx: ConversationContext,
                     intent: ParsedIntent) -> FlowResult:
        if ctx.state == FlowState.REGISTRO_AVISO:
            return await self._handle_aviso(ctx, intent)
        if ctx.state == FlowState.REGISTRO_NOMBRE:
            return await self._handle_nombre(ctx, intent)
        if ctx.state == FlowState.REGISTRO_CONFIRMACION:
            return await self._handle_confirmacion(ctx, intent)
        if ctx.state == FlowState.REGISTRO_DIRECCION:
            return await self._handle_direccion(ctx, intent)
        return FlowResult(handled=False)

    # ── aviso ────────────────────────────────────────────────────────────
    async def iniciar(self, ctx: ConversationContext, contact_name: str = ""):
        """Número desconocido: muestra el aviso vigente con «Acepto»."""
        try:
            aviso = self.erp.get_aviso_privacidad()
        except Exception as exc:   # el ERP no respondió: no se registra a nadie
            logger.warning("Aviso de privacidad no disponible: %s", exc)
            aviso = None
        if not aviso:
            await self._continuar_sin_registro(
                ctx, "👋 ¡Hola! Por ahora no podemos registrarte, pero puedes hacer tu "
                     "pedido sin registrarte.")
            return
        ctx._producto_temp = {"contact_name": contact_name or "",
                              "aviso_version": aviso["version"]}
        await send_buttons(
            ctx.phone,
            body=f"👋 ¡Hola! Antes de registrarte:\n\n{aviso['texto']}",
            buttons=[{"id": BOTON_ACEPTO, "title": "Acepto"},
                     {"id": BOTON_NO_ACEPTO, "title": "No acepto"}])
        ctx.state = FlowState.REGISTRO_AVISO

    async def _handle_aviso(self, ctx, intent):
        respuesta = intent.action_id or ""
        texto = _normalizar(intent.raw_text)
        if respuesta == BOTON_ACEPTO or texto in ("acepto", "si acepto"):
            nombre = (ctx._producto_temp or {}).get("contact_name", "")
            if nombre and len(nombre) >= 2:
                await send_buttons(
                    ctx.phone, body=f"¡Gracias! ¿Tu nombre es *{nombre}*?",
                    buttons=[{"id": "confirm_nombre_si", "title": "✅ Sí, soy yo"},
                             {"id": "confirm_nombre_no", "title": "✏️ Otro nombre"}])
                return FlowResult(FlowState.REGISTRO_CONFIRMACION)
            await send_text(ctx.phone, "¡Gracias! ¿Cuál es tu nombre completo?")
            return FlowResult(FlowState.REGISTRO_NOMBRE)
        if respuesta == BOTON_NO_ACEPTO or texto in ("no acepto", "no"):
            await self._continuar_sin_registro(
                ctx, "Entendido. Puedes seguir pidiendo sin registrarte; no guardaremos "
                     "tus datos en nuestro registro de clientes.")
            return FlowResult(FlowState.IDLE)
        await send_buttons(
            ctx.phone, body="Para registrarte necesitamos que aceptes el aviso de privacidad.",
            buttons=[{"id": BOTON_ACEPTO, "title": "Acepto"},
                     {"id": BOTON_NO_ACEPTO, "title": "No acepto"}])
        return FlowResult(FlowState.REGISTRO_AVISO)

    async def _continuar_sin_registro(self, ctx, mensaje: str) -> None:
        ctx.invitado = True
        ctx._producto_temp = None
        ctx.state = FlowState.IDLE
        await send_text(ctx.phone, mensaje)
        await interactive.send_menu_principal(ctx.phone, "")

    # ── datos ────────────────────────────────────────────────────────────
    async def _handle_nombre(self, ctx, intent):
        nombre = intent.raw_text.strip()
        if not nombre or len(nombre) < 2:
            await send_text(ctx.phone, "Escribe tu nombre completo:")
            return FlowResult(FlowState.REGISTRO_NOMBRE)
        return await self._pedir_direccion(ctx, nombre)

    async def _handle_confirmacion(self, ctx, intent):
        aid = intent.action_id
        if aid == "confirm_nombre_si":
            nombre = (ctx._producto_temp or {}).get("contact_name", "Cliente")
            return await self._pedir_direccion(ctx, nombre)
        if aid == "confirm_nombre_no":
            await send_text(ctx.phone, "¿Cómo te llamas?")
            return FlowResult(FlowState.REGISTRO_NOMBRE)
        nombre = intent.raw_text.strip()
        if nombre and len(nombre) >= 2:
            return await self._pedir_direccion(ctx, nombre)
        await send_text(ctx.phone, "Escribe tu nombre:")
        return FlowResult(FlowState.REGISTRO_NOMBRE)

    async def _pedir_direccion(self, ctx, nombre):
        datos = dict(ctx._producto_temp or {})
        datos["nombre"] = nombre
        ctx._producto_temp = datos
        await send_text(ctx.phone, "¿Cuál es tu dirección para entregas? "
                                   "(escribe *omitir* si recoges en sucursal)")
        return FlowResult(FlowState.REGISTRO_DIRECCION)

    async def _handle_direccion(self, ctx, intent):
        texto = intent.raw_text.strip()
        direccion = "" if _normalizar(texto) in _OMITIR else texto
        return await self._registrar(ctx, direccion)

    async def _registrar(self, ctx, direccion):
        datos = ctx._producto_temp or {}
        nombre = datos.get("nombre") or "Cliente"
        try:
            registro = self.erp.registrar_cliente_con_aviso(
                nombre=nombre, telefono=ctx.phone, direccion=direccion,
                aviso_version=datos.get("aviso_version", ""))
        except Exception as exc:
            logger.warning("Registro por WhatsApp rechazado: %s", exc)
            registro = None
        if not registro:
            await self._continuar_sin_registro(
                ctx, "No pudimos completar tu registro. Puedes seguir pidiendo sin "
                     "registrarte y un asesor revisará tus datos.")
            return FlowResult(FlowState.IDLE)

        cliente_id = registro["cliente_id"]
        ctx.cliente_id = cliente_id
        ctx.cliente_nombre = nombre
        ctx.invitado = False
        ctx._producto_temp = None
        self.events.emit(WA_CLIENTE_REGISTRADO, {
            "cliente_id": cliente_id,
            "nombre": nombre,
            "telefono": ctx.phone,
            "aviso_version": registro.get("aviso_version", ""),
        }, sucursal_id=ctx.sucursal_id or None)
        await send_text(ctx.phone, f"✅ ¡Listo, *{nombre}*! Ya quedaste registrado.")
        await interactive.send_menu_principal(ctx.phone, nombre)
        return FlowResult(FlowState.IDLE)
