"""SDLC-WA-013 — el canal no inventa la sucursal 1.

- Ningún `or 1` / `= 1` como sucursal en el canal (los ids reales son UUIDv7).
- Sin sucursal resuelta, un pedido o cotización en curso no avanza: se le
  pregunta al cliente (decisión del responsable para el número global).
- Abrir el pedido desde el menú también exige sucursal.
- El buscador de productos usa la sucursal de la conversación.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from whatsapp_service.models.context import ConversationContext, FlowState
from whatsapp_service.router.message_router import MessageRouter

_SERVICE = Path(__file__).resolve().parents[1]
_BRANCH = "019a0000-0000-7000-8000-00000000b001"

_INVENTED = re.compile(
    r"sucursal_id\s*or\s*1\b|sucursal_id\s*:\s*int\s*=\s*1\b|"
    r"\.get\(\s*[\"']sucursal_id[\"']\s*,\s*1\s*\)")


def test_no_invented_branch_in_channel_code():
    offenders = []
    for path in _SERVICE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _INVENTED.search(line):
                offenders.append(f"{path.relative_to(_SERVICE)}:{lineno}")
    assert offenders == []


class _Store:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = None

    def get(self, _phone):
        return self.ctx

    def save(self, ctx):
        self.ctx = ctx


class _Matcher:
    def __init__(self):
        self.branches = []

    def set_sucursal(self, sucursal_id):
        self.branches.append(sucursal_id)


class _Parser:
    def __init__(self, intent):
        self.matcher = _Matcher()
        self._intent = intent

    async def parse(self, _msg):
        return self._intent


class _Flow:
    def __init__(self):
        self.calls = 0

    async def handle(self, ctx, intent):
        self.calls += 1
        return SimpleNamespace(new_state=ctx.state, handled=True)


def _route(ctx, intent, *, numero_branch=None, monkeypatch):
    import whatsapp_service.router.message_router as mr

    parser = _Parser(intent)
    router = MessageRouter(
        erp=SimpleNamespace(db=None, get_sucursales=lambda: [{"id": _BRANCH, "nombre": "Centro"}],
                            find_cliente_by_phone=lambda _p: {"id": "c-1", "nombre": "Ana"}),
        store=_Store(ctx), parser=parser, events=SimpleNamespace(),
        schedules=SimpleNamespace(esta_abierta=lambda _s: True), handoff=SimpleNamespace(),
    )
    router.intent_resolver = SimpleNamespace(resolve=lambda msg, c: parser.parse(msg))
    pedido = _Flow()
    router.pedido_flow = pedido
    router.cotizacion_flow = _Flow()
    router.menu_flow = _Flow()
    router._store_pending_intent = lambda c, i: None
    selected = []

    async def _select(phone, sucursales):
        selected.append(phone)

    async def _text(phone, text):
        return None

    monkeypatch.setattr(mr.interactive, "send_seleccion_sucursal", _select)
    monkeypatch.setattr(mr.interactive, "send_text", _text)
    msg = SimpleNamespace(from_number=ctx.phone, timestamp=None, text="confirmar",
                          interactive_title="", contact_name="Ana")
    cfg = SimpleNamespace(tipo=SimpleNamespace(value="global"), es_global=True,
                          sucursal_id=numero_branch, sucursal_nombre="")
    asyncio.run(router.route(msg, cfg))
    return SimpleNamespace(pedido=pedido, selected=selected, matcher=parser.matcher)


def _intent(intent, action_id=""):
    return SimpleNamespace(intent=intent, action_id=action_id, raw_text="confirmar",
                           products=[], confidence=1)


def test_order_in_progress_without_branch_asks_for_it(monkeypatch):
    ctx = ConversationContext(phone="+525512345678")
    ctx.cliente_id = "c-1"
    ctx.state = FlowState.PEDIDO_CONFIRMACION

    out = _route(ctx, _intent("menu_action", "confirm_pedido"), monkeypatch=monkeypatch)

    assert out.pedido.calls == 0
    assert out.selected == [ctx.phone]
    assert ctx.state == FlowState.SELECTING_BRANCH


def test_order_from_menu_requires_branch(monkeypatch):
    ctx = ConversationContext(phone="+525512345678")
    ctx.cliente_id = "c-1"

    out = _route(ctx, _intent("menu_action", "menu_pedido"), monkeypatch=monkeypatch)

    assert out.pedido.calls == 0
    assert out.selected == [ctx.phone]


def test_product_search_uses_the_conversation_branch(monkeypatch):
    ctx = ConversationContext(phone="+525512345678")
    ctx.cliente_id = "c-1"
    ctx.state = FlowState.PEDIDO_CATEGORIA

    out = _route(ctx, _intent("pedido"), numero_branch=_BRANCH, monkeypatch=monkeypatch)

    assert out.matcher.branches[-1] == _BRANCH
    assert out.pedido.calls == 1
