"""SDLC-WA-020 — las identidades del canal son UUIDv7: ningún `int()` sobre ellas.

Antes, `int(prod["id"])` y `int(action_id.split("_")[1])` lanzaban con un id
del catálogo canónico y el producto se descartaba en silencio (texto libre) o
la selección de lista no hacía nada.
"""
from __future__ import annotations

import ast
import asyncio
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from backend.shared.ids import new_uuid
from whatsapp_service.models.context import ConversationContext, FlowState

_SERVICE = Path(__file__).resolve().parents[1]
_PROD = "019a5b2c-7d3e-7f00-8a00-0000000000a1"
_PROD_2 = "019a5b2c-7d3e-7f00-8a00-0000000000a2"


def _is_identity(node: ast.AST) -> bool:
    text = ast.unparse(node).lower()
    return "id" in text.replace("width", "").replace("valid", "")


def test_no_int_cast_over_identities_in_the_channel():
    offenders = []
    for path in _SERVICE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "int" and node.args and _is_identity(node.args[0])):
                offenders.append(f"{path.relative_to(_SERVICE)}:{node.lineno}")
    assert offenders == []


def test_free_text_keeps_uuid_products_and_merges_quantities():
    from whatsapp_service.ai.intent_resolver import IntentResolver

    resolver = IntentResolver.__new__(IntentResolver)
    resolver.entity_extractor = SimpleNamespace(
        extract_products=lambda _t: [
            {"id": _PROD, "nombre": "Pechuga", "cantidad_solicitada": Decimal("1")},
            {"id": _PROD, "nombre": "Pechuga", "cantidad_solicitada": Decimal("2")},
            {"id": _PROD_2, "nombre": "Muslo", "cantidad_solicitada": Decimal("1")},
        ],
        normalize_product=lambda p: p,
    )
    resolver.parser = SimpleNamespace(_parse_regex=lambda _t: SimpleNamespace(products=[]))
    parsed = SimpleNamespace(intent="pedido", products=[], source="regex")

    out = resolver._enrich_products(parsed, SimpleNamespace(text="3 kilos de pechuga y muslo"))

    by_id = {p["id"]: p for p in out.products}
    assert set(by_id) == {_PROD, _PROD_2}
    assert by_id[_PROD]["cantidad_solicitada"] == Decimal("3")


def test_list_selection_with_uuid_product(monkeypatch):
    from whatsapp_service.flows import pedido_flow as pf

    asked = []

    async def _cantidad(phone, nombre, unidad):
        asked.append(nombre)

    monkeypatch.setattr(pf.interactive, "send_cantidad", _cantidad)
    seen = []

    def _get_producto(prod_id, sucursal_id):
        seen.append(prod_id)
        return {"id": prod_id, "nombre": "Pechuga", "unidad": "kg"}

    flow = pf.PedidoFlow(SimpleNamespace(get_producto=_get_producto), SimpleNamespace())
    ctx = ConversationContext(phone="+525512345678")
    ctx.sucursal_id = new_uuid()
    intent = SimpleNamespace(intent="select_product", action_id=f"prod_{_PROD}", raw_text="")

    result = asyncio.run(flow._handle_producto(ctx, intent))

    assert seen == [_PROD]
    assert asked == ["Pechuga"]
    assert result.new_state == FlowState.PEDIDO_CANTIDAD


def test_ai_products_with_uuid_reach_the_cart():
    from whatsapp_service.router.message_router import MessageRouter

    ctx = ConversationContext(phone="+525512345678")
    intent = SimpleNamespace(products=[{"id": _PROD, "nombre": "Pechuga",
                                        "cantidad_solicitada": Decimal("2"), "precio": Decimal("120")}],
                             delivery_type="", scheduled_at="")
    MessageRouter._apply_intent_to_order_context(SimpleNamespace(), ctx, intent)

    assert [i.producto_id for i in ctx.pedido_items] == [_PROD]


def test_branch_selection_with_uuid_branch(monkeypatch):
    from whatsapp_service.flows import sucursal_flow as sf

    async def _noop(*_a, **_k):
        return None

    monkeypatch.setattr(sf.interactive, "send_text", _noop)
    monkeypatch.setattr(sf.interactive, "send_menu_principal", _noop)
    branch = new_uuid()
    flow = sf.SucursalFlow(SimpleNamespace(get_sucursal=lambda sid: {"id": sid, "nombre": "Centro"}),
                           SimpleNamespace())
    ctx = ConversationContext(phone="+525512345678")
    intent = SimpleNamespace(intent="select_sucursal", action_id=f"suc_{branch}", raw_text="")

    result = asyncio.run(flow.handle(ctx, intent))

    assert ctx.sucursal_id == branch
    assert result.new_state == FlowState.IDLE


def test_confirm_order_keeps_the_uuid_sale_id():
    from whatsapp_service.application.confirm_order_use_case import (
        ConfirmWhatsAppOrderCommand, ConfirmWhatsAppOrderUseCase,
    )

    venta_id = new_uuid()
    erp = SimpleNamespace(crear_pedido_wa=lambda **_k: {"venta_id": venta_id, "folio": "WA-1",
                                                        "total": Decimal("100")},
                          get_credito_disponible=lambda _c: Decimal("0"))
    cmd = ConfirmWhatsAppOrderCommand(phone="+525512345678", cliente_id="c-1", sucursal_id=new_uuid(),
                                      tipo_entrega="sucursal", direccion="", items=[],
                                      pedido_programado=False)
    result = ConfirmWhatsAppOrderUseCase(erp).execute(cmd)

    assert result.venta_id == venta_id
