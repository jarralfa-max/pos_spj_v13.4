"""Pruebas básicas del canal: verificación del webhook, parseo, idempotencia,
teléfonos, límite por teléfono y envío.

SDLC-WA-048: venía de `pos_spj_v13.4/tests/test_wa_refactor.py`, fuera de CI y
con `sys.path` manipulado. Se retiraron las clases que importaban el paquete
`core.*` borrado (`WhatsAppClient`, `WhatsAppCredentialService` y los
repositorios de historial y configuración); la idempotencia de negocio usa el
esquema real del canal.
"""
from __future__ import annotations

import asyncio
import sqlite3
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Webhook verification
# ═══════════════════════════════════════════════════════════════════════════════

class TestWebhookVerification:

    def _run(self, coro):
        return asyncio.run(coro)

    def _get_verify_webhook(self):
        from whatsapp_service.webhook.whatsapp import verify_webhook
        return verify_webhook

    def test_correct_token_returns_challenge(self):
        """GET /webhook con token correcto devuelve challenge."""
        from whatsapp_service.config import settings as wa_settings
        verify_webhook = self._get_verify_webhook()
        with patch.object(wa_settings, "WA_VERIFY_TOKEN", "correct_token"):
            async def run():
                return await verify_webhook(
                    mode="subscribe", token="correct_token", challenge="abc123")
            resp = self._run(run())
            assert resp.body == b"abc123"
            assert resp.status_code == 200

    def test_wrong_token_returns_403(self):
        """GET /webhook con token incorrecto devuelve 403."""
        from whatsapp_service.config import settings as wa_settings
        verify_webhook = self._get_verify_webhook()
        with patch.object(wa_settings, "WA_VERIFY_TOKEN", "correct_token"):
            async def run():
                return await verify_webhook(
                    mode="subscribe", token="wrong_token", challenge="abc123")
            resp = self._run(run())
            assert resp.status_code == 403


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Parseo de mensajes
# ═══════════════════════════════════════════════════════════════════════════════

class TestMessageParsing:

    def _wa_payload(self, msg_type: str, **kwargs) -> dict:
        msg: dict = {"id": "msg_001", "from": "521234567890",
                     "timestamp": "1700000000", "type": msg_type}
        if msg_type == "text":
            msg["text"] = {"body": kwargs.get("body", "hola")}
        elif msg_type == "interactive":
            itype = kwargs.get("itype", "button_reply")
            if itype == "button_reply":
                msg["interactive"] = {
                    "type": "button_reply",
                    "button_reply": {"id": kwargs.get("id", "btn_1"),
                                     "title": kwargs.get("title", "Opción 1")}}
            else:
                msg["interactive"] = {
                    "type": "list_reply",
                    "list_reply": {"id": kwargs.get("id", "item_1"),
                                   "title": kwargs.get("title", "Item 1")}}
        payload = {"object": "whatsapp_business_account", "entry": [{"changes": [
            {"value": {"messages": [msg],
                       "metadata": {"phone_number_id": "pn_001"}}}]}]}
        return payload

    def test_parse_text_message(self):
        from whatsapp_service.models.message import IncomingMessage
        payload = self._wa_payload("text", body="quiero hacer un pedido")
        msg = IncomingMessage.from_webhook(payload)
        assert msg is not None
        assert msg.text == "quiero hacer un pedido"
        assert msg.from_number == "521234567890"

    def test_parse_interactive_button(self):
        from whatsapp_service.models.message import IncomingMessage
        payload = self._wa_payload("interactive", itype="button_reply",
                                   id="confirm", title="Confirmar")
        msg = IncomingMessage.from_webhook(payload)
        assert msg is not None
        assert msg.interactive_id == "confirm"

    def test_parse_interactive_list(self):
        from whatsapp_service.models.message import IncomingMessage
        payload = self._wa_payload("interactive", itype="list_reply",
                                   id="prod_tacos", title="Tacos")
        msg = IncomingMessage.from_webhook(payload)
        assert msg is not None
        assert msg.interactive_id == "prod_tacos"


# ═══════════════════════════════════════════════════════════════════════════════
# 3. Idempotencia
# ═══════════════════════════════════════════════════════════════════════════════

class TestIdempotency:

    def test_duplicate_message_is_detected(self, tmp_path):
        from whatsapp_service.state.conversation import ConversationStore
        db_path = str(tmp_path / "conv.db")
        store = ConversationStore(db_path)
        store.log_message("msg_dup_001", "+521234", "in", "hola")
        assert store.is_duplicate("msg_dup_001") is True

    def test_new_message_is_not_duplicate(self, tmp_path):
        from whatsapp_service.state.conversation import ConversationStore
        db_path = str(tmp_path / "conv.db")
        store = ConversationStore(db_path)
        assert store.is_duplicate("msg_brand_new") is False


def _channel_db():
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(":memory:")
    migrate_channel_schema(conn)
    return conn


class TestBusinessIdempotency:

    def test_run_once_returns_same_result_for_same_action_key(self):
        from whatsapp_service.state.business_idempotency import BusinessIdempotencyService
        conn = _channel_db()
        service = BusinessIdempotencyService(conn)
        calls = {"n": 0}

        def _callback():
            calls["n"] += 1
            return {"venta_id": 10, "folio": "WA-XYZ"}

        r1 = service.run_once("confirm_order:+521:abc:1:sucursal", "+521", "confirm_order", _callback)
        r2 = service.run_once("confirm_order:+521:abc:1:sucursal", "+521", "confirm_order", _callback)
        assert r1["venta_id"] == 10
        assert r2["venta_id"] == 10
        assert calls["n"] == 1

    def test_fail_stores_error_for_action(self):
        from whatsapp_service.state.business_idempotency import BusinessIdempotencyService
        conn = _channel_db()
        service = BusinessIdempotencyService(conn)

        with pytest.raises(RuntimeError):
            service.run_once(
                "confirm_payment:123:50.00",
                "+521",
                "confirm_payment",
                lambda: (_ for _ in ()).throw(RuntimeError("payment failed")),
            )
        rec = service.get("confirm_payment:123:50.00")
        assert rec is not None
        assert rec.status == "failed"
        assert "payment failed" in rec.error


class TestPhoneNormalization:

    def test_normalize_to_e164_variants(self):
        from whatsapp_service.phone_number import normalize_to_e164
        # SDLC-WA-012: 521 y 52 son el mismo número; el E.164 canónico es +52.
        assert normalize_to_e164("+5214421234567") == "+524421234567"
        assert normalize_to_e164("5214421234567") == "+524421234567"
        assert normalize_to_e164("524421234567") == "+524421234567"
        assert normalize_to_e164("4421234567") == "+524421234567"
        assert normalize_to_e164("whatsapp:+5214421234567") == "+524421234567"

    def test_normalize_empty_invalid(self):
        from whatsapp_service.phone_number import normalize_to_e164, normalize_to_digits, possible_match_key
        assert normalize_to_e164("") == ""
        assert normalize_to_digits("abc") == ""
        assert possible_match_key("abc") == ""


# ═══════════════════════════════════════════════════════════════════════════════
# 4. Rate limiting
# ═══════════════════════════════════════════════════════════════════════════════

class TestRateLimit:

    def test_under_limit_is_allowed(self):
        from whatsapp_service.middleware.rate_limiter import RateLimiter
        rl = RateLimiter()
        for _ in range(5):
            assert rl.is_allowed("+52_test_rate") is True

    def test_over_limit_is_blocked(self):
        from whatsapp_service.middleware.rate_limiter import RateLimiter
        rl = RateLimiter()
        for _ in range(100):
            rl.is_allowed("+52_test_rate_2")
        result = rl.is_allowed("+52_test_rate_2")
        assert result is False


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Sender sin credenciales
# ═══════════════════════════════════════════════════════════════════════════════

class TestSenderNoCredentials:

    def test_send_raises_without_credentials(self):
        """_get_whatsapp_config sin BD ni .env debe lanzar ValueError."""
        from whatsapp_service.messaging import sender as _sender  # pre-import so patch target resolves
        with patch.object(_sender, "WA_ACCESS_TOKEN", None), \
             patch.object(_sender, "WA_PHONE_NUMBER_ID", None), \
             patch.object(_sender, "ERP_DB_PATH", "/nonexistent/path.db"):
            with pytest.raises(ValueError):
                _sender._get_whatsapp_config(sucursal_id=None)


# ═══════════════════════════════════════════════════════════════════════════════
# 6. Sender con mock HTTP
# ═══════════════════════════════════════════════════════════════════════════════

class TestSenderMockHttp:

    def test_send_text_calls_graph_api(self):
        from whatsapp_service.messaging import sender as _sender  # pre-import
        _fake_url = "https://graph.facebook.com/v21.0/phone_id_test/messages"
        with patch.object(_sender, "_get_whatsapp_config",
                          return_value=("token_test", "phone_id_test")), \
             patch.object(_sender, "get_wa_api_url", return_value=_fake_url):
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_client = MagicMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(return_value=mock_resp)

            with patch("httpx.AsyncClient", return_value=mock_client):
                result = asyncio.run(
                    _sender.send_text("+521234567890", "Hola test"))
                assert result is True
                mock_client.post.assert_called_once()
