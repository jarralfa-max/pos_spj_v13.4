"""Regresiones del webhook en vivo (fase 9).

SDLC-WA-048: venía de `pos_spj_v13.4/tests/test_wa_phase9_regression.py`, fuera
de CI y cargando `config.settings` por ruta (otro objeto de módulo que el que
lee el webhook); ahora importa el paquete `whatsapp_service`.
"""
import json
import asyncio
from types import SimpleNamespace


def _run(coro):
    return asyncio.run(coro)


def _runtime(**parts):
    """SDLC-WA-016: el webhook lee sus piezas del runtime de la app, no de
    globals del módulo."""
    values = {"store": None, "number_router": None, "message_router": None,
              "composition_root": None, "rate_limiter": None}
    values.update(parts)
    return SimpleNamespace(**values)


def _text_payload(from_number="5215550001111", msg_id="m1", body="hola"):
    return {
        "entry": [{
            "changes": [{
                "value": {
                    "metadata": {"phone_number_id": "pn-1"},
                    "messages": [{
                        "id": msg_id,
                        "from": from_number,
                        "timestamp": "1700000000",
                        "type": "text",
                        "text": {"body": body},
                    }]
                }
            }]
        }]
    }


class _Req:
    def __init__(self, payload: dict, headers=None):
        self._body = json.dumps(payload).encode("utf-8")
        self.headers = headers or {}
        self.client = SimpleNamespace(host="127.0.0.1")

    async def body(self):
        return self._body


def test_webhook_invalid_signature_returns_403(monkeypatch):
    from whatsapp_service.webhook import whatsapp as wh
    monkeypatch.setattr("whatsapp_service.config.settings.WA_APP_SECRET", "secret", raising=False)
    # SDLC-WA-016: la firma la verifica el WebhookAuthenticator.
    monkeypatch.setattr("whatsapp_service.bootstrap.webhook_authenticator.verify_signature",
                        lambda *_args, **_kwargs: False)
    req = _Req(_text_payload(), headers={"X-Hub-Signature-256": "sha256=bad"})
    resp = _run(wh.receive_message(req, _runtime()))
    assert getattr(resp, "status_code", None) == 403


def test_webhook_status_update_is_ignored(monkeypatch):
    from whatsapp_service.webhook import whatsapp as wh
    monkeypatch.setenv("WA_ALLOW_UNSIGNED_WEBHOOKS", "1")
    req = _Req({"entry": [{"changes": [{"value": {"statuses": [{"id": "x", "status": "read"}]}}]}]})
    out = _run(wh.receive_message(req, _runtime()))
    assert out["status"] == "ok"


def test_webhook_group_message_is_ignored(monkeypatch):
    from whatsapp_service.webhook import whatsapp as wh
    monkeypatch.setenv("WA_ALLOW_UNSIGNED_WEBHOOKS", "1")
    req = _Req(_text_payload(from_number="12036300@g.us"))
    out = _run(wh.receive_message(req, _runtime()))
    assert out["status"] == "ok"


def test_webhook_rate_limit_blocks_processing(monkeypatch):
    from whatsapp_service.webhook import whatsapp as wh
    monkeypatch.setenv("WA_ALLOW_UNSIGNED_WEBHOOKS", "1")
    store = SimpleNamespace(
        is_duplicate=lambda _mid: False,
        log_message=lambda *_args, **_kwargs: None,
    )
    number_router = SimpleNamespace(route=lambda _msg: SimpleNamespace())
    called = {"n": 0}

    async def _route(_msg, _cfg):
        called["n"] += 1
    message_router = SimpleNamespace(route=_route)

    req = _Req(_text_payload(msg_id="m2"))
    out = _run(wh.receive_message(req, _runtime(
        store=store, number_router=number_router, message_router=message_router,
        rate_limiter=SimpleNamespace(is_allowed=lambda _phone: False))))
    assert out["status"] == "ok"
    assert called["n"] == 0


def test_sender_fails_without_credentials(monkeypatch):
    from whatsapp_service.messaging import sender
    monkeypatch.setattr(sender, "_get_whatsapp_config", lambda _sid=None: (_ for _ in ()).throw(ValueError("no config")))
    ok = _run(sender.send_text("+5215550001111", "hola"))
    assert ok is False
