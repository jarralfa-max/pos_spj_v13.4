"""Firma HMAC de llamadas servicio→ERP (SDLC-WA-009).

El microservicio de WhatsApp llamaba al ERP con una cabecera `X-API-Key` fija:
sin firma, sin marca de tiempo, sin nonce y sin decir quién llama. Desde
SDLC-WA-009 cada solicitud lleva:

    X-SPJ-Service-Id      código de la identidad de servicio (`whatsapp-channel`)
    X-SPJ-Key-Id          `kid` de la llave con que se firmó (rotación con 2 llaves)
    X-SPJ-Timestamp       segundos UNIX (entero)
    X-SPJ-Nonce           valor aleatorio de un solo uso
    X-SPJ-Correlation-Id  id de trazabilidad (SÍ entra en la firma)
    X-SPJ-Signature       HMAC-SHA256 hex de la cadena canónica

Cadena canónica (una línea por campo)::

    SPJ-SERVICE-REQUEST/1
    <MÉTODO>
    <ruta sin dominio, con query>
    <service_id>
    <key_id>
    <timestamp>
    <nonce>
    <correlation_id>
    <sha256 hex del cuerpo>

Módulo hoja y puro (sin base de datos): lo usan el firmante del microservicio y
el verificador del ERP (`backend/security/service_identity/`), así que ambos
lados no pueden divergir.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

SCHEME = "SPJ-SERVICE-REQUEST/1"
MAX_SKEW_SECONDS = 120

H_SERVICE = "X-SPJ-Service-Id"
H_KEY_ID = "X-SPJ-Key-Id"
H_TIMESTAMP = "X-SPJ-Timestamp"
H_NONCE = "X-SPJ-Nonce"
H_CORRELATION = "X-SPJ-Correlation-Id"
H_SIGNATURE = "X-SPJ-Signature"

SIGNED_HEADERS = (H_SERVICE, H_KEY_ID, H_TIMESTAMP, H_NONCE, H_CORRELATION, H_SIGNATURE)


def canonical_request(*, method: str, path: str, service_id: str, key_id: str,
                      timestamp: str, nonce: str, correlation_id: str, body: bytes) -> bytes:
    return "\n".join((
        SCHEME, method.upper(), path, service_id, key_id, str(timestamp), nonce,
        correlation_id, hashlib.sha256(body or b"").hexdigest(),
    )).encode("utf-8")


def sign(secret: str, **fields) -> str:
    return hmac.new(secret.encode("utf-8"), canonical_request(**fields),
                    hashlib.sha256).hexdigest()


def signed_headers(*, method: str, path: str, body: bytes, service_id: str, key_id: str,
                   secret: str, correlation_id: str | None = None,
                   now: float | None = None, nonce: str | None = None) -> dict[str, str]:
    """Cabeceras completas para una solicitud firmada."""
    if not secret:
        raise ValueError("Sin secreto de servicio: no se puede firmar la solicitud")
    if not key_id:
        raise ValueError("Sin identificador de llave (kid): no se puede firmar la solicitud")
    timestamp = str(int(time.time() if now is None else now))
    nonce = nonce or secrets.token_hex(16)
    correlation_id = correlation_id or secrets.token_hex(8)
    firma = sign(secret, method=method, path=path, service_id=service_id, key_id=key_id,
                 timestamp=timestamp, nonce=nonce, correlation_id=correlation_id, body=body)
    return {
        H_SERVICE: service_id, H_KEY_ID: key_id, H_TIMESTAMP: timestamp, H_NONCE: nonce,
        H_CORRELATION: correlation_id, H_SIGNATURE: firma,
    }
