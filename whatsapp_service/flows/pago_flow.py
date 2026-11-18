# flows/pago_flow.py — Flujo de pago y anticipos
"""
Maneja selección de método de pago y registro de anticipos.
"""
from __future__ import annotations
from whatsapp_service.domain.money import dumps_decimal
from decimal import Decimal
from whatsapp_service.models.context import ConversationContext, FlowState
from whatsapp_service.parser.intent_parser import ParsedIntent
from whatsapp_service.flows.base_flow import BaseFlow, FlowResult
from whatsapp_service.erp.events import WA_ANTICIPO_PAGADO, PAYMENT_RECEIVED
from whatsapp_service.messaging.sender import send_text, send_buttons
from whatsapp_service.messaging import interactive
from whatsapp_service.config.settings import get_mp_access_token


class PagoFlow(BaseFlow):

    async def handle(self, ctx: ConversationContext,
                     intent: ParsedIntent) -> FlowResult:

        state = ctx.state

        if state == FlowState.PAGO_METODO:
            return await self._handle_metodo(ctx, intent)

        if state == FlowState.PAGO_ESPERANDO:
            return await self._handle_esperando(ctx, intent)

        return FlowResult(handled=False)

    async def iniciar_pago(self, ctx: ConversationContext, total: Decimal):
        """Inicia el flujo de selección de método de pago."""
        await interactive.send_metodo_pago(ctx.phone, total)
        ctx.state = FlowState.PAGO_METODO

    async def _handle_metodo(self, ctx, intent):
        aid = intent.action_id

        if aid == "pago_efectivo":
            await send_text(ctx.phone,
                "💵 Pagarás en efectivo al momento de recibir.\n"
                "Tu pedido queda confirmado. ✅")
            return FlowResult(FlowState.IDLE)

        if aid == "pago_link":
            link = await self._generar_link_pago(ctx)
            if link:
                await send_text(ctx.phone,
                    f"💳 Paga con este link:\n{link}\n\n"
                    f"Te avisaremos cuando confirmemos tu pago.")
            else:
                await send_text(ctx.phone,
                    "⚠️ No pudimos generar el link de pago.\n"
                    "Contacta a la sucursal directamente.")
            return FlowResult(FlowState.PAGO_ESPERANDO)

        if aid == "pago_terminal":
            await send_text(ctx.phone,
                "💳 Pagarás con terminal al recoger/recibir.\n"
                "Tu pedido queda confirmado. ✅")
            return FlowResult(FlowState.IDLE)

        await interactive.send_metodo_pago(ctx.phone, ctx.total_pedido())
        return FlowResult(FlowState.PAGO_METODO)

    async def _handle_esperando(self, ctx, intent):
        """Esperando confirmación de pago (MercadoPago webhook lo confirma)."""
        await send_text(ctx.phone,
            "⏳ Aún estamos esperando la confirmación de tu pago.\n"
            "Si ya pagaste, espera un momento — se confirma automáticamente.")
        return FlowResult(FlowState.PAGO_ESPERANDO)

    async def _generar_link_pago(self, ctx) -> str:
        """Genera link de pago de MercadoPago."""
        mp_access_token = get_mp_access_token()
        if not mp_access_token:
            return ""
        try:
            import httpx
            from datetime import datetime, timezone, timedelta

            total = ctx.total_pedido()

            # external_reference = venta_id:phone para identificar inequívocamente
            # el pedido en el webhook (un mismo cliente puede tener varios pedidos abiertos)
            venta_id = getattr(ctx, 'last_venta_id', None)
            ext_ref = f"{venta_id}:{ctx.phone}" if venta_id else ctx.phone

            # El link expira en 24 horas para evitar pagos de links abandonados
            expiration = (
                datetime.now(timezone.utc) + timedelta(hours=24)
            ).strftime("%Y-%m-%dT%H:%M:%S.000-00:00")

            payload = {
                "items": [{
                    "title": "Pedido SPJ POS",
                    "quantity": 1,
                    "unit_price": total,
                    "currency_id": "MXN",
                }],
                "back_urls": {
                    "success": "https://spjpos.com/pago/ok",
                    "failure": "https://spjpos.com/pago/error",
                },
                "auto_return": "approved",
                "external_reference": ext_ref,
                "expiration_date_to": expiration,
                "expires": True,
            }
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    "https://api.mercadopago.com/checkout/preferences",
                    content=dumps_decimal(payload),
                    headers={
                        "Authorization": f"Bearer {mp_access_token}",
                        "Content-Type": "application/json",
                    })
                if resp.status_code in (200, 201):
                    data = resp.json()
                    return data.get("init_point", "")
        except Exception:
            pass
        return ""
