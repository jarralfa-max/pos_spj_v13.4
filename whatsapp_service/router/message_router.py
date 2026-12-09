# router/message_router.py — Orquestador principal de mensajes
"""
Recibe mensaje parseado → determina qué flow ejecutar → actualiza estado.

Orden de decisión:
1. ¿Número tipo notificaciones/interno? → ignorar o flujo especial
2. ¿Respuesta a ajuste pendiente? → aplicar/rechazar ajuste delivery
3. Resolver intención del mensaje
4. Si la intención requiere sucursal y no hay sucursal, pedirla y guardar intención pendiente
5. ¿Necesita registrarse? → RegistroFlow
6. ¿Está en medio de un flujo? → Continuar ese flow
7. ¿Es intención nueva? → Iniciar flow correspondiente
8. Fallback → MenuFlow
"""
from __future__ import annotations
from whatsapp_service.domain.money import dumps_decimal, loads_decimal
from whatsapp_service.domain.money import to_decimal

import json
import logging
from typing import Any, Dict

from whatsapp_service.models.message import IncomingMessage
from whatsapp_service.models.context import FlowState
from whatsapp_service.parser.intent_parser import IntentParser
from whatsapp_service.config.numbers import NumeroConfig, NumeroTipo
from whatsapp_service.config.schedules import ScheduleService
from whatsapp_service.state.conversation import ConversationStore
from whatsapp_service.erp.bridge import AmbiguousCustomerPhoneError, ERPBridge
from whatsapp_service.erp.events import WAEventEmitter
from whatsapp_service.flows.sucursal_flow import SucursalFlow
from whatsapp_service.flows.registro_flow import RegistroFlow
from whatsapp_service.flows.menu_flow import MenuFlow
from whatsapp_service.flows.pedido_flow import PedidoFlow
from whatsapp_service.flows.repetir_flow import RepetirFlow
from whatsapp_service.flows.cotizacion_flow import CotizacionFlow
from whatsapp_service.flows.pago_flow import PagoFlow
from whatsapp_service.flows.base_flow import FlowResult
from whatsapp_service.messaging import interactive
from whatsapp_service.messaging.sender import replying_from, send_text
from whatsapp_service.middleware.handoff import HandoffService
from whatsapp_service.ai.intent_resolver import IntentResolver

from whatsapp_service.infrastructure.security.redaction import redact_phone
logger = logging.getLogger("wa.router")


class RouteContext:
    def __init__(self, router: "MessageRouter", msg: IncomingMessage, numero_cfg: NumeroConfig):
        self.router = router
        self.msg = msg
        self.numero_cfg = numero_cfg
        self.ctx = None
        self.intent = None


class MessageMiddleware:
    async def handle(self, rc: RouteContext) -> bool:
        return False


class NotificationNumberGuard(MessageMiddleware):
    async def handle(self, rc: RouteContext) -> bool:
        if rc.numero_cfg.tipo == NumeroTipo.NOTIFICACIONES:
            logger.debug("Mensaje ignorado: número solo notificaciones")
            return True
        return False


class MarketingConsentMiddleware(MessageMiddleware):
    """SDLC-WA-035: baja/alta de promociones con la frase exacta o el botón."""

    async def handle(self, rc: RouteContext) -> bool:
        from whatsapp_service.domain.whatsapp.marketing_consent import (
            classify_marketing_command,
        )
        msg = rc.msg
        comando = classify_marketing_command(
            getattr(msg, "text", "") or getattr(msg, "interactive_title", ""),
            getattr(msg, "interactive_id", "") or "")
        if comando is None:
            return False
        return await rc.router._handle_marketing_command(rc.msg, comando)


class AdjustmentResponseMiddleware(MessageMiddleware):
    async def handle(self, rc: RouteContext) -> bool:
        return await rc.router._handle_adjustment_response(rc.msg)


class NumberBranchAssignmentMiddleware(MessageMiddleware):
    async def handle(self, rc: RouteContext) -> bool:
        if rc.numero_cfg.sucursal_id and not rc.ctx.sucursal_id:
            rc.ctx.sucursal_id = rc.numero_cfg.sucursal_id
            rc.ctx.sucursal_nombre = rc.numero_cfg.sucursal_nombre
        return False


class BranchSelectionMiddleware(MessageMiddleware):
    async def handle(self, rc: RouteContext) -> bool:
        if not rc.intent or not rc.router._intent_requires_branch(rc.intent):
            return False
        if rc.ctx.sucursal_id:
            return False
        rc.router._store_pending_intent(rc.ctx, rc.intent)
        sucursales = rc.router.erp.get_sucursales()
        await interactive.send_seleccion_sucursal(rc.msg.from_number, sucursales)
        rc.ctx.state = FlowState.SELECTING_BRANCH
        rc.router.store.save(rc.ctx)
        return True


class CancelFlowMiddleware(MessageMiddleware):
    async def handle(self, rc: RouteContext) -> bool:
        if rc.intent.intent in ("cancel", "cancelar") and rc.ctx.state != FlowState.IDLE:
            rc.ctx.reset_flow()
            await send_text(rc.ctx.phone, "❌ Operación cancelada. Cuando quieras iniciar de nuevo, escribe *hola* o *pedido*.")
            rc.router.store.save(rc.ctx)
            return True
        return False


#: Estados del registro con aviso de privacidad (SDLC-WA-034).
REGISTRO_STATES = (FlowState.REGISTRO_AVISO, FlowState.REGISTRO_NOMBRE,
                   FlowState.REGISTRO_CONFIRMACION, FlowState.REGISTRO_DIRECCION)


class CustomerIdentificationMiddleware(MessageMiddleware):
    async def handle(self, rc: RouteContext) -> bool:
        if rc.ctx.cliente_id:
            return False
        try:
            cliente = rc.router.erp.find_cliente_by_phone(rc.msg.from_number)
        except AmbiguousCustomerPhoneError as exc:
            # SDLC-WA-012: dos clientes con el mismo teléfono. No se adivina a
            # quién cargarle el pedido ni se da de alta un tercero.
            logger.warning("Identidad sin resolver: %s", exc)
            await send_text(
                rc.msg.from_number,
                "Tu número está registrado en más de una cuenta. Para cuidar tus "
                "pedidos y tu saldo, un asesor confirmará tu cuenta antes de continuar.")
            return True
        if cliente:
            rc.ctx.cliente_id = cliente["id"]
            rc.ctx.cliente_nombre = cliente["nombre"]
            return False
        if getattr(rc.ctx, "invitado", False):
            # SDLC-WA-034: no aceptó el aviso; sigue como no registrado.
            return False
        if rc.ctx.state not in REGISTRO_STATES:
            await rc.router.registro_flow.iniciar(rc.ctx, rc.msg.contact_name)
            rc.router.store.save(rc.ctx)
            return True
        return False


class MessagePipeline:
    def __init__(self, middlewares):
        self.middlewares = middlewares

    async def run(self, rc: RouteContext) -> bool:
        for mw in self.middlewares:
            if await mw.handle(rc):
                return True
        return False


class FlowRegistry:
    def __init__(self, router: "MessageRouter"):
        self.router = router

    async def dispatch_active_flow(self, ctx, intent):
        if ctx.state == FlowState.SELECTING_BRANCH:
            return await self.router._handle_branch_selection(ctx, intent)
        if ctx.state in REGISTRO_STATES:
            return await self.router.registro_flow.handle(ctx, intent)
        if (ctx.state.value.startswith("pedido_") or ctx.state.value.startswith("cotizacion_"))                 and not ctx.sucursal_id:
            # SDLC-WA-013: sin sucursal resuelta no se inventa una; se pregunta
            # (decisión del responsable para el número global).
            return await self.router._ask_for_branch(ctx, intent)
        if ctx.state.value.startswith("pedido_"):
            if (ctx.state == FlowState.PEDIDO_CATEGORIA and
                    not self.router.schedules.esta_abierta(ctx.sucursal_id)):
                proximo = self.router.schedules.proximo_horario_apertura(ctx.sucursal_id)
                await interactive.send_fuera_de_horario(ctx.phone, proximo or "mañana")
                ctx.pedido_programado = True
            return await self.router.pedido_flow.handle(ctx, intent)
        if ctx.state.value.startswith("cotizacion_"):
            return await self.router.cotizacion_flow.handle(ctx, intent)
        if ctx.state.value.startswith("pago_"):
            return await self.router.pago_flow.handle(ctx, intent)
        if ctx.state == FlowState.CONSULTA_FOLIO:
            return await self.router.menu_flow.handle(ctx, intent)
        return None

    async def dispatch_new_intent_or_fallback(self, ctx, intent):
        if intent.intent in ("pedido", "menu_action") and intent.action_id in ("menu_pedido", ""):
            if getattr(intent, "products", None):
                self.router._apply_intent_to_order_context(ctx, intent)
                await interactive.send_mas_productos(ctx.phone, ctx.resumen_pedido())
                return FlowResult(FlowState.PEDIDO_MAS_PRODUCTOS)
            if intent.intent == "pedido" and not intent.action_id:
                ctx.state = FlowState.PEDIDO_CATEGORIA
                await send_text(ctx.phone, "Claro. Escríbeme el producto y cantidad, por ejemplo: *2 kilos de pechuga*.")
                return FlowResult(FlowState.PEDIDO_CATEGORIA)
            ctx.state = FlowState.PEDIDO_CATEGORIA
            return await self.router.pedido_flow.handle(ctx, intent)
        if intent.intent == "repetir" or intent.action_id == "menu_repetir":
            return await self.router.repetir_flow.handle(ctx, intent)
        if intent.intent in ("cotizacion",) or intent.action_id == "menu_cotizacion":
            ctx.state = FlowState.COTIZACION_ARMANDO
            return await self.router.cotizacion_flow.handle(ctx, intent)
        return await self.router.menu_flow.handle(ctx, intent)


class MessageRouter:
    def __init__(self, erp: ERPBridge, store: ConversationStore,
                 parser: IntentParser, events: WAEventEmitter,
                 schedules: ScheduleService, handoff: HandoffService):
        self.erp = erp
        self.store = store
        self.parser = parser
        self.events = events
        self.schedules = schedules
        self.handoff = handoff
        self.intent_resolver = IntentResolver(parser=parser, db=erp.db)

        self.sucursal_flow = SucursalFlow(erp, events)
        self.registro_flow = RegistroFlow(erp, events)
        self.menu_flow = MenuFlow(erp, events)
        self.pedido_flow = PedidoFlow(erp, events)
        self.repetir_flow = RepetirFlow(erp, events)
        self.cotizacion_flow = CotizacionFlow(erp, events)
        self.pago_flow = PagoFlow(erp, events)
        self.pre_intent_pipeline = MessagePipeline([
            NotificationNumberGuard(),
            MarketingConsentMiddleware(),
            AdjustmentResponseMiddleware(),
            NumberBranchAssignmentMiddleware(),
        ])
        self.post_intent_pipeline = MessagePipeline([
            BranchSelectionMiddleware(),
            CancelFlowMiddleware(),
            CustomerIdentificationMiddleware(),
        ])
        self.flow_registry = FlowRegistry(self)

    async def _handle_marketing_command(self, msg: IncomingMessage, comando: str) -> bool:
        from whatsapp_service.domain.whatsapp.marketing_consent import OPT_OUT
        try:
            if comando == OPT_OUT:
                self.erp.baja_promociones(
                    msg.from_number,
                    origen=getattr(msg, "interactive_id", "") or (msg.text or "").strip())
                await send_text(
                    msg.from_number,
                    "Listo, ya no te enviaremos promociones. Seguirás recibiendo los avisos de "
                    "tus pedidos, pagos y cotizaciones. Si quieres volver a recibirlas, "
                    "escribe ALTA.")
                return True
            resultado = self.erp.alta_promociones(msg.from_number,
                                                  origen=(msg.text or "").strip() or "ALTA")
            if resultado and resultado.get("registrado"):
                await send_text(msg.from_number, "¡Listo! Volverás a recibir nuestras "
                                                 "promociones. Para dejar de recibirlas escribe BAJA.")
            else:
                await send_text(msg.from_number, "Para recibir promociones primero necesitas "
                                                 "registrarte. Escribe *hola* para empezar.")
            return True
        except Exception as exc:
            logger.error("No se pudo registrar %s de promociones: %s", comando, exc)
            await send_text(msg.from_number, "No pudimos registrar tu solicitud en este momento. "
                                             "Intenta de nuevo en unos minutos.")
            return True

    async def _handle_adjustment_response(self, msg: IncomingMessage) -> bool:
        raw = (msg.text or msg.interactive_title or "").strip().lower()
        if not raw:
            return False
        accept_tokens = ("aceptar ajuste", "acepto ajuste", "acepto", "aceptar", "si acepto", "sí acepto")
        reject_tokens = ("rechazar ajuste", "rechazo ajuste", "rechazo", "rechazar", "no acepto")
        # SDLC-WA-005: el rechazo se evalúa primero, porque "no acepto"
        # contiene "acepto".
        accepted = False if any(t in raw for t in reject_tokens) else True if any(t in raw for t in accept_tokens) else None
        if accepted is None:
            return False
        try:
            # SDLC-WA-029: comando idempotente a Orders (antes UPDATE directo a
            # `delivery_items`/`delivery_orders` legacy desde el canal).
            # operation_id UUIDv7 lo genera el bridge; repetir «acepto» es
            # inocuo (el dominio trata la aceptación repetida como no-op).
            result = self.erp.responder_ajuste_peso(msg.from_number, accepted)
            if not result:
                return False
            if result.get("resultado") == "PENDING_STAFF_APPROVAL":
                await send_text(msg.from_number, f"👍 Recibimos tu aceptación del ajuste de tu pedido *{result['folio']}*.\nPor el monto, la sucursal lo confirmará y te avisaremos.")
            elif accepted:
                await send_text(msg.from_number, f"✅ Ajuste aceptado para tu pedido *{result['folio']}*.\nTotal actualizado: *${to_decimal(result['total']):.2f}*.")
            else:
                await send_text(msg.from_number, f"❌ Ajuste rechazado para tu pedido *{result['folio']}*.\nMantendremos el pedido con la cantidad original.")
            return True
        except Exception as exc:
            logger.error("Error procesando respuesta de ajuste: %s", exc, exc_info=True)
            return False

    async def route(self, msg: IncomingMessage, numero_cfg: NumeroConfig):
        # SDLC-WA-013: las respuestas salen por el número que recibió el mensaje.
        with replying_from(getattr(numero_cfg, "phone_number_id", None)):
            await self._route(msg, numero_cfg)

    async def _route(self, msg: IncomingMessage, numero_cfg: NumeroConfig):
        rc = RouteContext(self, msg, numero_cfg)
        rc.ctx = self.store.get(msg.from_number)
        rc.ctx.numero_tipo = numero_cfg.tipo.value
        rc.ctx.last_activity = msg.timestamp

        if await self.pre_intent_pipeline.run(rc):
            return

        ctx = rc.ctx
        # SDLC-WA-013: el buscador tarifica y da existencia con la sucursal de
        # esta conversación, no con la lista base.
        matcher = getattr(self.parser, "matcher", None)
        if matcher is not None and hasattr(matcher, "set_sucursal"):
            matcher.set_sucursal(ctx.sucursal_id or "")
        intent = await self.intent_resolver.resolve(msg, ctx)
        rc.intent = intent
        logger.info("MSG %s → intent=%s, state=%s, products=%d",
                    redact_phone(msg.from_number), intent.intent, ctx.state.value,
                    len(getattr(intent, "products", []) or []))

        if intent.intent in ("sucursal", "change_branch"):
            self._store_pending_intent(ctx, intent)
            sucursales = self.erp.get_sucursales()
            if ctx.sucursal_id:
                await interactive.send_text(ctx.phone, f"Sucursal actual: *{ctx.sucursal_nombre or ctx.sucursal_id}*.\nSelecciona la sucursal a usar para este pedido.")
            await interactive.send_seleccion_sucursal(ctx.phone, sucursales)
            ctx.state = FlowState.SELECTING_BRANCH
            self.store.save(ctx)
            return

        if await self.post_intent_pipeline.run(rc):
            return

        result = await self.flow_registry.dispatch_active_flow(ctx, intent)
        if result is None or not result.handled:
            result = await self.flow_registry.dispatch_new_intent_or_fallback(ctx, intent)
        if result:
            ctx.state = result.new_state
        self.store.save(ctx)

    def _intent_requires_branch(self, intent) -> bool:
        return (intent.intent in ("pedido", "cotizacion", "create_order", "create_quote", "schedule_order")
                or getattr(intent, "action_id", "") in ("menu_pedido", "menu_cotizacion"))

    async def _ask_for_branch(self, ctx, intent):
        """SDLC-WA-013: guarda la intención y pide la sucursal; el pedido en
        curso conserva sus productos y sigue al elegirla."""
        from whatsapp_service.parser.intent_parser import ParsedIntent
        pending = intent if self._intent_requires_branch(intent) else ParsedIntent(
            intent="pedido" if ctx.state.value.startswith("pedido_") else "cotizacion",
            source="branch_required")
        self._store_pending_intent(ctx, pending)
        await interactive.send_seleccion_sucursal(ctx.phone, self.erp.get_sucursales())
        ctx.state = FlowState.SELECTING_BRANCH
        return FlowResult(FlowState.SELECTING_BRANCH)

    def _store_pending_intent(self, ctx, intent) -> None:
        payload = self._intent_to_payload(intent)
        self.store.db.execute(
            "INSERT INTO pending_intents(phone,payload_json,updated_at) VALUES(?,?,datetime('now')) "
            "ON CONFLICT(phone) DO UPDATE SET payload_json=excluded.payload_json, updated_at=excluded.updated_at",
            (ctx.phone, dumps_decimal(payload, ensure_ascii=False, default=str)),
        )
        self.store.db.commit()

    def _pop_pending_intent(self, ctx):
        row = self.store.db.execute("SELECT payload_json FROM pending_intents WHERE phone=?", (ctx.phone,)).fetchone()
        if not row:
            return None
        self.store.db.execute("DELETE FROM pending_intents WHERE phone=?", (ctx.phone,))
        self.store.db.commit()
        try:
            from whatsapp_service.parser.intent_parser import ParsedIntent
            payload = loads_decimal(row[0] or "{}")
            parsed = ParsedIntent(
                intent=payload.get("intent", "unknown"),
                confidence=to_decimal(payload.get("confidence", 1) or 1),
                action_id=payload.get("action_id", ""),
                products=payload.get("products", []),
                number=to_decimal(payload.get("number", 0) or 0),
                raw_text=payload.get("raw_text", ""),
                source=payload.get("source", "pending"),
            )
            for key, value in payload.get("extra", {}).items():
                setattr(parsed, key, value)
            return parsed
        except Exception as exc:
            logger.warning("No se pudo restaurar intención pendiente: %s", exc)
            return None

    def _intent_to_payload(self, intent) -> Dict[str, Any]:
        payload = {
            "intent": getattr(intent, "intent", "unknown"),
            "confidence": getattr(intent, "confidence", 1),
            "action_id": getattr(intent, "action_id", ""),
            "products": getattr(intent, "products", []) or [],
            "number": getattr(intent, "number", 0),
            "raw_text": getattr(intent, "raw_text", ""),
            "source": getattr(intent, "source", ""),
            "extra": {},
        }
        for attr in ("delivery_type", "scheduled_at", "branch_reference", "workflow_type", "needs_clarification", "clarification_question"):
            if hasattr(intent, attr):
                payload["extra"][attr] = getattr(intent, attr)
        return payload

    async def _handle_branch_selection(self, ctx, intent):
        result = await self.sucursal_flow.handle(ctx, intent)
        if result and result.handled and result.new_state == FlowState.IDLE:
            pending = self._pop_pending_intent(ctx)
            if pending and self._intent_requires_branch(pending):
                return await self.flow_registry.dispatch_new_intent_or_fallback(ctx, pending)
        return result

    def _apply_intent_to_order_context(self, ctx, intent) -> None:
        from whatsapp_service.models.context import PedidoItem
        for prod in getattr(intent, "products", []) or []:
            try:
                ctx.pedido_items.append(PedidoItem(
                    producto_id=str(prod["id"]),  # SDLC-WA-020: UUIDv7
                    nombre=prod["nombre"],
                    cantidad=to_decimal(prod.get("cantidad_solicitada", 1) or 1),
                    unidad=prod.get("unidad_solicitada") or prod.get("unidad", "kg"),
                    precio_unitario=to_decimal(prod.get("precio", 0) or 0),
                ))
            except Exception as exc:
                logger.debug("Producto inválido ignorado en intención IA: %s (%s)", prod, exc)
        delivery_type = getattr(intent, "delivery_type", "") or ""
        if delivery_type in ("home_delivery", "domicilio"):
            ctx.pedido_tipo_entrega = "domicilio"
        elif delivery_type in ("pickup", "mostrador", "sucursal"):
            ctx.pedido_tipo_entrega = "sucursal"
        scheduled_at = getattr(intent, "scheduled_at", "") or ""
        if scheduled_at:
            ctx.pedido_fecha_entrega = scheduled_at
            ctx.pedido_programado = True
