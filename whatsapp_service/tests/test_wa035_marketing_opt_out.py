"""SDLC-WA-035 — palabras exactas de baja/alta, nunca CANCELAR sola; la baja sólo
bloquea marketing; el control de marketing falla cerrado; el bridge se cierra."""
import asyncio

import pytest

import whatsapp_service.messaging.sender as sender_mod
from whatsapp_service.domain.whatsapp.marketing_consent import (
    OPT_IN,
    OPT_OUT,
    OPT_OUT_BUTTON_ID,
    MessageCategory,
    category_for,
    classify_marketing_command,
)
from whatsapp_service.models.message import OutgoingMessage


@pytest.mark.parametrize("texto", [
    "BAJA", "baja", " Stop ", "alto", "Cancelar promociones", "NO MÁS PROMOCIONES",
    "no mas  promociones", "Desuscribir", "Dejar de recibir promociones",
])
def test_exact_opt_out_phrases(texto):
    assert classify_marketing_command(texto) == OPT_OUT


@pytest.mark.parametrize("texto", [
    "CANCELAR", "cancelar", "quiero darme de baja ya", "baja de precio?", "stop!", "",
    "cancelar pedido",
])
def test_not_opt_out(texto):
    assert classify_marketing_command(texto) is None


def test_button_and_opt_in_phrases():
    assert classify_marketing_command("", OPT_OUT_BUTTON_ID) == OPT_OUT
    assert classify_marketing_command("Alta") == OPT_IN
    assert classify_marketing_command("quiero promociónes") == OPT_IN


def test_transactional_and_marketing_catalogue():
    for kind in ("ORDER_CONFIRMATION", "WEIGHT_ADJUSTMENT_APPROVAL", "PAYMENT_LINK_REQUESTED",
                 "PAYMENT_RECEIVED", "ORDER_READY", "DRIVER_ON_THE_WAY", "ORDER_DELIVERED",
                 "QUOTE_REQUESTED", "CUSTOMER_INITIATED_REPLY", "OPT_OUT_CONFIRMATION"):
        assert category_for(kind) is MessageCategory.TRANSACTIONAL
    for kind in ("PROMOTION", "CAMPAIGN", "SWEEPSTAKE", "UNSOLICITED_REMINDER",
                 "LOYALTY_POINTS", "LOYALTY_REWARD", "ALGO_NUEVO"):
        assert category_for(kind) is MessageCategory.MARKETING


class _Bridge:
    estado = None
    falla = False
    cerrados = 0

    def __init__(self, *_a, **_k):
        pass

    def estado_promociones(self, phone):
        if _Bridge.falla:
            raise RuntimeError("ERP caído")
        return _Bridge.estado

    def find_cliente_by_phone(self, phone):
        return None

    def close(self):
        _Bridge.cerrados += 1


@pytest.fixture
def puente(monkeypatch):
    import whatsapp_service.erp.bridge as bridge_mod
    monkeypatch.setattr(bridge_mod, "ERPBridge", _Bridge)
    _Bridge.estado, _Bridge.falla, _Bridge.cerrados = None, False, 0
    enviados = []

    def _config(*_a, **_k):
        return "token", "phone-id"

    async def _post(url, payload, headers, **_):
        enviados.append(payload)
        return {"ok": True, "status_code": 200, "provider_message_id": "x", "error": None,
                "raw": None}

    monkeypatch.setattr(sender_mod, "_get_whatsapp_config", _config)
    monkeypatch.setattr(sender_mod, "_post_message", _post)
    return enviados


def _send(category):
    return asyncio.run(sender_mod.send_message(
        OutgoingMessage(to="5215598765432", text="hola", category=category)))


def test_marketing_requires_granted_marketing_consent(puente):
    _Bridge.estado = {"registrado": True, "marketing_permitido": False}
    assert _send("MARKETING") is False
    _Bridge.estado = {"registrado": True, "marketing_permitido": True}
    assert _send("MARKETING") is True
    assert len(puente) == 1


def test_marketing_fails_closed_on_error_and_closes_bridge(puente):
    _Bridge.falla = True
    assert _send("MARKETING") is False
    assert puente == []
    assert _Bridge.cerrados >= 1


def test_opt_out_never_blocks_transactional(puente):
    _Bridge.estado = {"registrado": True, "marketing_permitido": False}
    assert _send("TRANSACTIONAL") is True


def test_router_handles_opt_out_before_any_flow(monkeypatch):
    import whatsapp_service.router.message_router as router_mod
    from whatsapp_service.domain.whatsapp.marketing_consent import OPT_OUT as BAJA

    textos = []

    async def _text(to, body, **_):
        textos.append(body)
        return True

    monkeypatch.setattr(router_mod, "send_text", _text)

    class _ERP:
        def __init__(self):
            self.bajas = []

        def baja_promociones(self, telefono, origen=""):
            self.bajas.append((telefono, origen))
            return {"registrado": True}

    class _Msg:
        from_number = "5215598765432"
        text = "Baja"
        interactive_id = ""
        interactive_title = ""

    router = router_mod.MessageRouter.__new__(router_mod.MessageRouter)
    router.erp = _ERP()
    assert asyncio.run(router._handle_marketing_command(_Msg(), BAJA)) is True
    assert router.erp.bajas == [("5215598765432", "Baja")]
    assert "ya no te enviaremos promociones" in textos[0]
    assert "pedidos" in textos[0]


def test_failed_opt_out_is_not_confirmed(monkeypatch):
    import whatsapp_service.router.message_router as router_mod

    textos = []

    async def _text(to, body, **_):
        textos.append(body)
        return True

    monkeypatch.setattr(router_mod, "send_text", _text)

    class _ERP:
        def baja_promociones(self, *_a, **_k):
            raise RuntimeError("sin contrato")

    class _Msg:
        from_number = "5215598765432"
        text = "STOP"
        interactive_id = ""
        interactive_title = ""

    router = router_mod.MessageRouter.__new__(router_mod.MessageRouter)
    router.erp = _ERP()
    assert asyncio.run(router._handle_marketing_command(_Msg(), OPT_OUT)) is True
    assert "No pudimos registrar" in textos[0]


# --- Fase C (respuesta del 2026-12-01): botón «No más promociones» ---------------

def test_opt_out_button_label_fits_whatsapp_limit():
    from whatsapp_service.domain.whatsapp.marketing_consent import (
        OPT_OUT_BUTTON_TITLE, OPT_OUT_TYPED_PHRASE,
    )
    assert OPT_OUT_BUTTON_TITLE == "No más promociones"
    assert len(OPT_OUT_BUTTON_TITLE) <= 20
    # el texto largo tecleado se sigue reconociendo, y también la etiqueta del botón
    assert classify_marketing_command(OPT_OUT_TYPED_PHRASE) == OPT_OUT
    assert classify_marketing_command("", "", ) is None
    assert classify_marketing_command("No más promociones") == OPT_OUT


def _payload_de(puente, **kwargs):
    _Bridge.estado = {"registrado": True, "marketing_permitido": True}
    ok = asyncio.run(sender_mod.send_message(OutgoingMessage(to="5215598765432", **kwargs)))
    return ok, (puente[-1] if puente else None)


def test_marketing_text_gets_opt_out_button(puente):
    ok, payload = _payload_de(puente, text="2x1 hoy", category="MARKETING")
    assert ok is True
    botones = payload["interactive"]["action"]["buttons"]
    assert botones == [{"type": "reply",
                        "reply": {"id": OPT_OUT_BUTTON_ID, "title": "No más promociones"}}]
    assert payload["interactive"]["body"]["text"] == "2x1 hoy"


def test_marketing_buttons_keep_callers_and_add_opt_out_once(puente):
    ok, payload = _payload_de(puente, text="Promo", category="MARKETING",
                              buttons=[{"id": "ver", "title": "Ver promo"}])
    ids = [b["reply"]["id"] for b in payload["interactive"]["action"]["buttons"]]
    assert ok is True and ids == ["ver", OPT_OUT_BUTTON_ID]
    ok, payload = _payload_de(puente, text="Promo", category="MARKETING",
                              buttons=[{"id": OPT_OUT_BUTTON_ID, "title": "No más promociones"}])
    ids = [b["reply"]["id"] for b in payload["interactive"]["action"]["buttons"]]
    assert ids == [OPT_OUT_BUTTON_ID]


def test_marketing_with_three_buttons_is_not_sent_without_opt_out(puente):
    ok, payload = _payload_de(puente, text="Promo", category="MARKETING", buttons=[
        {"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"id": "c", "title": "C"}])
    assert ok is False and payload is None


def test_marketing_list_gets_opt_out_row(puente):
    ok, payload = _payload_de(puente, text="Catálogo", category="MARKETING", list_sections=[
        {"title": "Cortes", "rows": [{"id": "r1", "title": "Arrachera"}]}])
    secciones = payload["interactive"]["action"]["sections"]
    assert ok is True
    assert secciones[-1]["rows"] == [{"id": OPT_OUT_BUTTON_ID, "title": "No más promociones"}]
    assert secciones[0]["rows"] == [{"id": "r1", "title": "Arrachera"}]


def test_transactional_messages_get_no_opt_out_button(puente):
    ok, payload = _payload_de(puente, text="Tu pedido va en camino")
    assert ok is True and payload["type"] == "text"
