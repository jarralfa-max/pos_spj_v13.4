from __future__ import annotations
from decimal import Decimal
from whatsapp_service.domain.money import HUNDRED, ZERO, quantize_money, to_decimal

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List

logger = logging.getLogger("wa.confirm_order")


@dataclass
class ConfirmWhatsAppOrderCommand:
    phone: str
    cliente_id: str
    sucursal_id: str
    tipo_entrega: str
    direccion: str
    items: List[Dict]
    pedido_programado: bool = False


@dataclass
class ConfirmWhatsAppOrderResult:
    venta_id: str
    folio: str
    total: Decimal
    anticipo_requerido: bool
    anticipo_monto: Decimal
    # SDLC-WA-021: líneas tarifadas por el ERP y si el total difiere del que
    # vio el cliente en la conversación (precio cambiado entre consulta y
    # confirmación).
    items: List[Dict] = field(default_factory=list)
    precio_actualizado: bool = False


def _conversation_total(items: List[Dict]) -> Decimal:
    return quantize_money(sum(
        (to_decimal(i.get("cantidad", 0) or 0) * to_decimal(i.get("precio_unitario", 0) or 0)
         for i in items), ZERO))


def confirmed_order_summary(result: "ConfirmWhatsAppOrderResult",
                            conversation_items: List[Dict]) -> str:
    """Resumen del pedido con lo que registró el ERP (no con el precio guardado
    en la conversación). Avisa si el precio cambió desde la consulta."""
    nombres = {str(i.get("producto_id")): i for i in conversation_items}
    lines = []
    if result.precio_actualizado:
        lines.append("⚠️ El precio cambió desde tu consulta: tu pedido quedó al precio vigente.\n")
    for it in result.items or []:
        conv = nombres.get(str(it.get("producto_id")), {})
        subtotal = quantize_money(to_decimal(it.get("subtotal", 0) or 0))
        lines.append(f"• {conv.get('nombre', '')}: {it.get('cantidad')} "
                     f"{conv.get('unidad', '')} — ${subtotal:.2f}".replace("  ", " "))
    lines.append(f"\n*Total: ${quantize_money(result.total):.2f}*")
    return "\n".join(lines)


class ConfirmWhatsAppOrderUseCase:
    """
    Caso de uso de confirmación de pedido WhatsApp.

    Responsabilidad:
    - El flow conversa y recolecta intención.
    - El caso de uso confirma el pedido contra el ERP.
    - La política de anticipo se consulta en el motor oficial del ERP.

    Nota arquitectónica:
    No se debe hardcodear 50% ni consultar columnas inventadas en WhatsApp.
    La migración v13 define `anticipo_reglas.pct_anticipo`, `monto_desde`
    y `monto_hasta`; por eso se delega a AnticipoCotizacionService cuando está
    disponible.
    """

    def __init__(self, erp, orchestrator=None):
        self.erp = erp
        self.orchestrator = orchestrator

    def execute(self, cmd: ConfirmWhatsAppOrderCommand) -> ConfirmWhatsAppOrderResult:
        # SDLC-WA-021: al ERP sólo van referencias (producto, cantidad, unidad);
        # el precio lo pone el dueño al registrar.
        referencias = [{k: it[k] for k in ("producto_id", "nombre", "cantidad", "unidad")
                        if k in it} for it in cmd.items]
        order = self.erp.crear_pedido_wa(
            items=referencias,
            cliente_id=cmd.cliente_id,
            sucursal_id=cmd.sucursal_id,
            tipo_entrega=cmd.tipo_entrega,
            direccion=cmd.direccion,
        )

        venta_id = str(order["venta_id"])  # SDLC-WA-020: UUIDv7, sin int()
        folio = str(order["folio"])
        total = to_decimal(order["total"])

        anticipo_requerido = False
        anticipo_monto = ZERO

        if self.orchestrator:
            orch = self.orchestrator.procesar_pedido_wa(
                venta_id=venta_id,
                folio=folio,
                total=total,
                cliente_id=cmd.cliente_id,
                items=cmd.items,
                tipo_entrega=cmd.tipo_entrega,
                direccion=cmd.direccion,
            )
            anticipo_requerido = bool(orch.get("anticipo_requerido", False))
            anticipo_monto = to_decimal(orch.get("anticipo_monto", 0) or 0)
        else:
            policy = self._evaluate_advance_policy(cmd, total)
            anticipo_requerido = bool(policy.get("requiere", False))
            anticipo_monto = to_decimal(policy.get("monto", 0) or 0)

        return ConfirmWhatsAppOrderResult(
            venta_id=venta_id,
            folio=folio,
            total=total,
            anticipo_requerido=anticipo_requerido,
            anticipo_monto=anticipo_monto,
            items=list(order.get("items") or []),
            precio_actualizado=quantize_money(total) != _conversation_total(cmd.items),
        )

    def _evaluate_advance_policy(self, cmd: ConfirmWhatsAppOrderCommand, total: Decimal) -> Dict[str, Any]:
        """Evalúa anticipo con el servicio oficial del ERP y fallbacks seguros.

        Orden:
        1. Respetar `requiere_anticipo` si existe en ERPBridge.
        2. Usar `core.services.anticipo_service.AnticipoCotizacionService`.
        3. Usar método legacy `erp.calcular_anticipo_rules` si es compatible.
        4. Fallback defensivo usando `anticipo_config.pct_default`.
        """
        try:
            if hasattr(self.erp, "requiere_anticipo"):
                requiere = bool(self.erp.requiere_anticipo(
                    cmd.cliente_id, total, cmd.pedido_programado
                ))
                if not requiere:
                    return {"requiere": False, "monto": ZERO, "razon": "politica_erp_exenta"}
        except Exception as exc:
            logger.warning("No se pudo evaluar requiere_anticipo; se usará política completa: %s", exc)

        # SDLC-WA-005: aquí se importaba `core.services.anticipo_service`, que
        # ya no existe; la rama siempre caía al except. La regla del anticipo
        # es SDLC-WA-004.

        # Compatibilidad temporal con implementaciones antiguas del bridge.
        try:
            if hasattr(self.erp, "calcular_anticipo_rules"):
                info = self.erp.calcular_anticipo_rules(cmd.cliente_id, total, cmd.items)
                if isinstance(info, dict):
                    return info
        except Exception as exc:
            logger.warning("calcular_anticipo_rules legacy falló; se usará fallback defensivo: %s", exc)

        pct = self._get_default_advance_pct(default=Decimal("30"))
        return {
            "requiere": pct > 0,
            "pct": pct,
            "monto": quantize_money(total * pct / HUNDRED),
            "razon": "fallback_pct_default",
            "exento": pct <= 0,
        }

    def _items_for_advance_policy(self, items: List[Dict]) -> List[Dict]:
        """Enriquece items para AnticipoCotizacionService sin cambiar el flow."""
        enriched: List[Dict] = []
        for item in items:
            row = dict(item)
            cantidad = to_decimal(row.get("cantidad", 0) or 0)
            precio = to_decimal(row.get("precio_unitario", 0) or 0)
            row.setdefault("subtotal", quantize_money(cantidad * precio))

            if not row.get("categoria") and row.get("producto_id"):
                try:
                    prod = self.erp.db.execute(
                        "SELECT COALESCE(pc.name, '') FROM products p "
                        "LEFT JOIN product_categories pc ON pc.id = p.category_id "
                        "WHERE p.id=?",
                        (row.get("producto_id"),),
                    ).fetchone()
                    if prod:
                        row["categoria"] = prod[0] or ""
                except Exception:
                    row.setdefault("categoria", "")
            enriched.append(row)
        return enriched

    def _get_default_advance_pct(self, default: Decimal = Decimal("30.0")) -> Decimal:
        try:
            row = self.erp.db.execute(
                "SELECT valor FROM anticipo_config WHERE clave='pct_default' LIMIT 1"
            ).fetchone()
            if row and row[0] is not None:
                return to_decimal(row[0])
        except Exception:
            pass
        return to_decimal(default)
