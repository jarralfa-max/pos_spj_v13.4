# infrastructure/security/redaction.py — redacción de datos sensibles (WA-1)
"""
Helpers de enmascarado para logs. Ver whatsapp_security_audit.md §4: antes de
esto el microservicio no tenía ningún equivalente al enmascarado que ya usa
`core/services/whatsapp_credential_service.py:_mask_token` para mostrar
credenciales en la UI — los logs de éxito de envío (`messaging/sender.py`)
imprimían el teléfono normalizado completo.

No son secretos per se (el teléfono ya es visible en la conversación de
WhatsApp), pero son dato personal — se redactan por política uniforme de
logging, no porque el valor en sí sea sensible como un token.
"""
from __future__ import annotations

import re


def redact_phone(phone: str) -> str:
    """Conserva los últimos 4 dígitos, enmascara el resto (ej. `***4567`)."""
    if not phone:
        return "***"
    digits_only = "".join(ch for ch in phone if ch.isdigit())
    if len(digits_only) < 4:
        return "***"
    return "***" + digits_only[-4:]


def redact_secret(value: str) -> str:
    """Enmascara un secreto/token: primeros 4 + relleno + últimos 4.

    Mismo patrón que `core/services/whatsapp_credential_service.py:
    _mask_token` — se mantiene consistente con `SecretStore.mask` en
    `infrastructure/secrets/secret_store.py`.
    """
    if not value or len(value) <= 8:
        return "***"
    return value[:4] + "*" * (len(value) - 8) + value[-4:]


# SDLC-WA-011: contenido sensible dentro del texto de un mensaje. Secuencias de
# 8 o más dígitos (teléfonos, tarjetas, CLABE; admiten espacios, guiones y
# puntos entre grupos) conservan sólo sus últimos 4; los correos se ocultan.
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DIGIT_RUN_RE = re.compile(r"\+?\d(?:[\s.-]?\d){7,}")


def _mask_digit_run(match: "re.Match[str]") -> str:
    digits = "".join(ch for ch in match.group(0) if ch.isdigit())
    return "***" + digits[-4:]


def redact_sensitive_text(text: str) -> str:
    """Enmascara teléfonos, tarjetas, cuentas y correos dentro de un texto libre."""
    if not text:
        return text or ""
    return _DIGIT_RUN_RE.sub(_mask_digit_run, _EMAIL_RE.sub("***@***", text))


# SDLC-WA-011 (decisión del responsable del 2026-12-09): las bitácoras del canal
# (`wa_event_log`, `whatsapp_webhook_deliveries`) se conservan 90 días con la
# CONDICIÓN de no guardar contenido de mensajes ni datos personales: sólo
# identificadores, estados, tipos de evento y errores. `redact_event_payload`
# es el único filtro por el que pasa el `data_json` de `wa_event_log`.

#: Llaves cuyo valor es contenido o dato personal: se omiten del registro.
#: Nombres (del cliente o del producto: el id ya identifica), direcciones,
#: textos libres (mensaje, notas) y correos.
_EVENT_LOG_DROPPED_KEYS = frozenset({
    "nombre", "name", "cliente", "customer", "cliente_nombre", "customer_name",
    "contact_name", "full_name", "razon_social", "rfc",
    "direccion", "address", "domicilio", "delivery_address", "direccion_entrega",
    "mensaje", "message", "text", "texto", "body", "content", "caption",
    "message_preview", "notas", "nota", "notes", "comentario", "comentarios",
    "observaciones", "instrucciones",
    "email", "correo",
})


def _is_phone_key(key: str) -> bool:
    return ("phone" in key or "telefono" in key or key in ("tel", "from_number")
            or key.endswith("_tel"))


def redact_event_payload(data):
    """Copia de `data` apta para una bitácora del canal.

    - Llaves de contenido o dato personal (`_EVENT_LOG_DROPPED_KEYS`): se omiten.
    - Teléfonos (llaves `*phone*`, `*telefono*`, `*_tel`): `redact_phone`, también
      dentro de listas (`phones`).
    - Diccionarios y listas anidados (p. ej. `items`) reciben el mismo trato.
    - Todo lo demás (ids, folios, importes, estados, tipos, conteos) se conserva.

    No muta `data`: el mismo payload puede alimentar la bandeja del ERP.
    """
    if isinstance(data, dict):
        clean = {}
        for key, value in data.items():
            low = str(key).lower()
            if low in _EVENT_LOG_DROPPED_KEYS:
                continue
            if _is_phone_key(low):
                if isinstance(value, (list, tuple, set)):
                    clean[key] = [redact_phone(str(v)) for v in value if v]
                elif value in (None, ""):
                    clean[key] = value
                else:
                    clean[key] = redact_phone(str(value))
                continue
            clean[key] = redact_event_payload(value)
        return clean
    if isinstance(data, (list, tuple)):
        return [redact_event_payload(item) for item in data]
    return data
