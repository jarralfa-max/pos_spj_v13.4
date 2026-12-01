"""WebhookSignatureVerifier — SET-19 "Webhooks". Implements
`backend.domain.integrations.webhook_verification_ports.WebhookSignatureVerifierPort`.

Deliberately **reimplements**, rather than imports,
`whatsapp_service/middleware/hmac_validator.py`'s two functions
(`verify_signature`, `verify_mp_signature`) — WhatsApp is a separate,
independently-deployed FastAPI microservice (CLAUDE.md §14: "Arquitecto
como servicio independiente"), and this backend must not import across
that service boundary. Both schemes are stateless, well-specified HMAC
verification with no hardware/vendor dependency, so — the same "safe to
build for real" judgment SET-12 made for print routing — this is a real
adapter, faithfully mirroring the reference implementation's logic byte
for byte, not a Protocol stub.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Mapping

from backend.domain.integrations.enums import WebhookSignatureScheme

# SDLC-PAY-010: las cabeceras HTTP no distinguen mayúsculas; se comparan en
# minúsculas (antes `x-signature` no se encontraba).
_HEADER_SIGNATURE = "x-hub-signature-256"
_HEADER_MP_SIGNATURE = "x-signature"
_HEADER_MP_REQUEST_ID = "x-request-id"
#: Ventana anti-replay del `ts` firmado (misma que el microservicio, WA-002).
MP_MAX_AGE_SECONDS = 300
#: Un `ts` menor a esto está en segundos; si no, en milisegundos (WA-002).
_MP_TS_MILLISECONDS_FROM = 10 ** 12


def _lower(headers) -> dict:
    return {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}


class WebhookSignatureVerifier:
    def verify(self, *, scheme: WebhookSignatureScheme, headers: dict, body: bytes, secret: str,
               query: Mapping[str, str] | None = None, now_ms: int | None = None,
               max_age_seconds: int = MP_MAX_AGE_SECONDS) -> bool:
        headers = _lower(headers)
        if scheme is WebhookSignatureScheme.NONE:
            return True
        if scheme is WebhookSignatureScheme.HMAC_SHA256_HEADER:
            return self._verify_hmac_sha256_header(headers, body, secret)
        if scheme is WebhookSignatureScheme.MERCADOPAGO_TS_V1:
            return self._verify_mercadopago_ts_v1(
                headers, secret, query=query or {}, now_ms=now_ms,
                max_age_seconds=max_age_seconds)
        return False

    @staticmethod
    def _verify_hmac_sha256_header(headers: dict, body: bytes, secret: str) -> bool:
        sig_header = headers.get(_HEADER_SIGNATURE, "")
        if not sig_header.startswith("sha256=") or not secret:
            return False
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig_header[len("sha256="):])

    @staticmethod
    def _verify_mercadopago_ts_v1(headers: dict, secret: str, *, query: Mapping[str, str],
                                  now_ms: int | None, max_age_seconds: int) -> bool:
        """SDLC-PAY-010: `data.id` sale del QUERY de la notificación (antes de
        una cabecera `data_id` que Mercado Pago no manda) y el `ts` firmado
        debe caer en la ventana (antes un ts viejo se aceptaba: replay)."""
        x_signature = headers.get(_HEADER_MP_SIGNATURE, "")
        x_request_id = headers.get(_HEADER_MP_REQUEST_ID, "")
        data_id = str(dict(query).get("data.id") or "")
        if not x_signature or not secret or not data_id:
            return False
        parts = dict(item.split("=", 1) for item in x_signature.split(",") if "=" in item)
        ts = parts.get("ts", "").strip()
        v1 = parts.get("v1", "").strip()
        if not ts or not v1:
            return False
        manifest = f"id:{(data_id or '').lower()};request-id:{x_request_id or ''};ts:{ts};"
        expected = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, v1):
            return False
        try:
            ts_value = int(ts)
        except ValueError:
            return False
        ts_ms = ts_value if ts_value >= _MP_TS_MILLISECONDS_FROM else ts_value * 1000
        ahora = now_ms if now_ms is not None else time.time_ns() // 1_000_000
        return abs(ahora - ts_ms) <= max_age_seconds * 1000
