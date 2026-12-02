"""SDLC-WA-034 — el número desconocido ve el aviso AP-WA-v1 con «Acepto»; si no
acepta sigue como no registrado y nada se guarda en Clientes; si acepta, el ERP
lo registra (nombre + dirección) con la versión aceptada."""
import asyncio

import pytest

import whatsapp_service.flows.registro_flow as registro_mod
from whatsapp_service.flows.registro_flow import BOTON_ACEPTO, BOTON_NO_ACEPTO, RegistroFlow
from whatsapp_service.models.context import ConversationContext, FlowState
from whatsapp_service.parser.intent_parser import ParsedIntent

AVISO = {"version": "AP-WA-v1", "vigente_desde": "2026-12-01",
         "texto": "Carnes SA usará tu nombre… Consulta https://x/aviso. ¿Aceptas?"}


class _ERP:
    def __init__(self, aviso=AVISO):
        self.aviso = aviso
        self.registros = []
        self.altas_legacy = 0

    def get_aviso_privacidad(self):
        return self.aviso

    def registrar_cliente_con_aviso(self, **datos):
        self.registros.append(datos)
        return {"cliente_id": "0190c0de-0000-7000-8000-000000000001",
                "aviso_version": datos["aviso_version"]}

    def create_cliente_minimo(self, *a, **k):   # el registro ya no debe usarlo
        self.altas_legacy += 1
        return "x"


class _Events:
    def __init__(self):
        self.emitted = []

    def emit(self, name, data, **_):
        self.emitted.append((name, data))


@pytest.fixture
def enviados(monkeypatch):
    salida = []

    async def _text(to, body, **_):
        salida.append(("text", body))
        return True

    async def _buttons(to, body, buttons, **_):
        salida.append(("buttons", body, [b["title"] for b in buttons]))
        return True

    async def _menu(to, nombre=""):
        salida.append(("menu", nombre))

    monkeypatch.setattr(registro_mod, "send_text", _text)
    monkeypatch.setattr(registro_mod, "send_buttons", _buttons)
    monkeypatch.setattr(registro_mod.interactive, "send_menu_principal", _menu)
    return salida


def _intent(texto="", action_id=""):
    return ParsedIntent(intent="texto", raw_text=texto, action_id=action_id)


def _run(coro):
    return asyncio.run(coro)


def test_unknown_number_sees_notice_with_accept_button(enviados):
    erp = _ERP()
    flow = RegistroFlow(erp, _Events())
    ctx = ConversationContext(phone="5215512345678")
    _run(flow.iniciar(ctx, "Ana"))
    assert ctx.state == FlowState.REGISTRO_AVISO
    tipo, cuerpo, botones = enviados[0]
    assert tipo == "buttons" and AVISO["texto"] in cuerpo
    assert botones == ["Acepto", "No acepto"]
    assert erp.registros == [] and erp.altas_legacy == 0


def test_not_accepting_continues_as_guest_without_saving(enviados):
    erp = _ERP()
    flow = RegistroFlow(erp, _Events())
    ctx = ConversationContext(phone="5215512345678")
    _run(flow.iniciar(ctx, "Ana"))
    resultado = _run(flow.handle(ctx, _intent(action_id=BOTON_NO_ACEPTO)))
    assert resultado.new_state == FlowState.IDLE
    assert ctx.invitado is True and ctx.cliente_id is None
    assert erp.registros == [] and erp.altas_legacy == 0


def test_accepting_registers_name_address_and_notice_version(enviados):
    erp = _ERP()
    eventos = _Events()
    flow = RegistroFlow(erp, eventos)
    ctx = ConversationContext(phone="5215512345678")
    _run(flow.iniciar(ctx, ""))
    r = _run(flow.handle(ctx, _intent(action_id=BOTON_ACEPTO)))
    ctx.state = r.new_state
    assert ctx.state == FlowState.REGISTRO_NOMBRE
    r = _run(flow.handle(ctx, _intent("Ana López")))
    ctx.state = r.new_state
    assert ctx.state == FlowState.REGISTRO_DIRECCION
    r = _run(flow.handle(ctx, _intent("Av. Juárez 10")))
    assert r.new_state == FlowState.IDLE
    assert erp.registros == [{"nombre": "Ana López", "telefono": "5215512345678",
                              "direccion": "Av. Juárez 10", "aviso_version": "AP-WA-v1"}]
    assert ctx.cliente_id and ctx.invitado is False
    assert erp.altas_legacy == 0


def test_notice_not_configured_never_registers(enviados):
    erp = _ERP(aviso=None)
    flow = RegistroFlow(erp, _Events())
    ctx = ConversationContext(phone="5215512345678")
    _run(flow.iniciar(ctx, "Ana"))
    assert ctx.invitado is True and ctx.state == FlowState.IDLE
    assert erp.registros == []


def test_guest_flag_survives_the_store(tmp_path):
    from whatsapp_service.state.conversation import ConversationStore
    store = ConversationStore(str(tmp_path / "ctx.db"))
    ctx = store.get("5215512345678")
    ctx.invitado = True
    store.save(ctx)
    assert ConversationStore(str(tmp_path / "ctx.db")).get("5215512345678").invitado is True
