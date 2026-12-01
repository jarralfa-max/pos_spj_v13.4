"""SDLC-WA-021: el precio guardado en la conversación no es el precio de registro.

Al confirmar, el pedido lo tarifica el ERP (`CaptureOrderUseCase`, SDLC-WA-003) y el
canal muestra el resumen que devuelve el ERP. Si el precio cambió entre la consulta
y la confirmación, se cobra el vigente y se avisa al cliente.
"""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from whatsapp_service.application.confirm_order_use_case import (
    ConfirmWhatsAppOrderCommand,
    ConfirmWhatsAppOrderUseCase,
    confirmed_order_summary,
)

PROD = "019a5b2c-7d3e-7f00-8a00-0000000000a1"


def _cmd():
    return ConfirmWhatsAppOrderCommand(
        phone="+525512345678", cliente_id="c-1", sucursal_id="s-1", tipo_entrega="sucursal",
        direccion="", items=[{"producto_id": PROD, "nombre": "Arrachera", "cantidad": Decimal("2"),
                              "unidad": "kg", "precio_unitario": Decimal("250")}])


def _erp(precio_vigente: str):
    total = Decimal(precio_vigente) * 2
    enviados = []

    def crear(**kw):
        enviados.append(kw)
        return {"venta_id": "o-1", "folio": "F-1", "total": total,
                "items": [{"producto_id": PROD, "cantidad": "2", "precio_unitario": precio_vigente,
                           "subtotal": str(total)}]}

    return SimpleNamespace(crear_pedido_wa=crear), enviados


def test_price_changed_between_query_and_confirmation_charges_current_and_warns():
    erp, _ = _erp("300.00")
    result = ConfirmWhatsAppOrderUseCase(erp).execute(_cmd())

    assert result.total == Decimal("600.00")
    assert result.precio_actualizado is True
    resumen = confirmed_order_summary(result, _cmd().items)
    assert "600.00" in resumen and "500.00" not in resumen
    assert "precio" in resumen.lower() and "vigente" in resumen.lower()


def test_unchanged_price_has_no_warning():
    erp, _ = _erp("250.00")
    result = ConfirmWhatsAppOrderUseCase(erp).execute(_cmd())
    assert result.precio_actualizado is False
    assert "vigente" not in confirmed_order_summary(result, _cmd().items).lower()


def test_conversation_price_is_never_sent_as_the_record_price():
    erp, enviados = _erp("300.00")
    ConfirmWhatsAppOrderUseCase(erp).execute(_cmd())
    assert all("precio_unitario" not in it for it in enviados[0]["items"])
