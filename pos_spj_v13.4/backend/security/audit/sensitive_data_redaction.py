"""SensitiveDataRedactionPolicy — SHELL-1 security foundation.

A safety net for structured logging and audit payloads: recursively masks
known-sensitive keys (`password`, `pin`, `token`, `api_key`, `authorization`,
`secret`, `card_data`, and close variants) so a stray `logger.info(payload)`
somewhere in the codebase can never leak a credential into log files.

This is a backstop, not a substitute for not logging secrets in the first
place — callers should still avoid passing raw credentials into logging
calls. `SensitiveDataRedactionFilter` wires this into the stdlib `logging`
module so it applies even when a call site gets it wrong.
"""
from __future__ import annotations

import logging
import re
from typing import Any

_SENSITIVE_KEY_FRAGMENTS = (
    "password", "contraseña", "contrasena", "pwd", "passwd",
    "pin",
    "token", "access_token", "refresh_token",
    "api_key", "apikey",
    "authorization", "auth_header", "bearer",
    "secret",
    "card_data", "card_number", "cvv", "cvc",
    "client_secret",
)

_REDACTED = "***REDACTED***"

# Matches `key: value` / `key=value` / `"key": "value"` style fragments in
# freeform text, so a sensitive value embedded in a formatted log message
# (not a dict) also gets masked.
_INLINE_PATTERN = re.compile(
    r"""(?i)\b(""" + "|".join(re.escape(f) for f in _SENSITIVE_KEY_FRAGMENTS) + r""")
        (["']?\s*[:=]\s*["']?)
        ([^\s"',}]+)
    """,
    re.VERBOSE,
)


# Secretos reconocibles por su FORMA, no por una clave delante (SDLC-SEC-006):
# `Bearer <token>`, Access Tokens / llaves de Mercado Pago (`APP_USR-…`,
# `TEST-…`) y cabeceras de firma de webhooks (`x-signature`, `x-hub-signature`).
# Se aplican ANTES del patrón clave=valor: así `Authorization: Bearer x` no
# deja el token suelto después de enmascarar sólo la palabra «Bearer».
_FREEFORM_PATTERNS = (
    (re.compile(r"(?i)\b(bearer)(\s+)[A-Za-z0-9\-._~+/]+=*"),
     lambda m: f"{m.group(1)}{m.group(2)}{_REDACTED}"),
    (re.compile(r"\b(APP_USR|TEST)-[0-9A-Za-z][0-9A-Za-z-]{15,}"),
     lambda m: f"{m.group(1)}-{_REDACTED}"),
    (re.compile(r"(?i)\b(x-(?:hub-)?signature(?:-256)?|x-request-signature)"
                r"(\s*[:=]\s*)[^\s\"',}]+(?:[,;][^\s\"',}]+)*"),
     lambda m: f"{m.group(1)}{m.group(2)}{_REDACTED}"),
)


def _is_sensitive_key(key: Any) -> bool:
    key_lower = str(key or "").lower()
    return any(fragment in key_lower for fragment in _SENSITIVE_KEY_FRAGMENTS)


def redact_mapping(data: Any) -> Any:
    """Recursively redact sensitive values in dicts/lists. Non-container
    values pass through unchanged; the input is never mutated in place."""
    if isinstance(data, dict):
        return {
            key: (_REDACTED if _is_sensitive_key(key) else redact_mapping(value))
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        redacted = [redact_mapping(item) for item in data]
        return type(data)(redacted) if isinstance(data, tuple) else redacted
    return data


def redact_text(text: str) -> str:
    """Redact `key=value`/`key: value` sensitive fragments inside a freeform
    string, e.g. a formatted log message."""
    if not text:
        return text
    for pattern, replacement in _FREEFORM_PATTERNS:
        text = pattern.sub(replacement, text)
    return _INLINE_PATTERN.sub(
        lambda m: m.group(0) if m.group(3) == _REDACTED
        else f"{m.group(1)}{m.group(2)}{_REDACTED}", text)


class SensitiveDataRedactionFilter(logging.Filter):
    """A `logging.Filter` that redacts `record.msg`/`record.args` in place.

    Attach to a handler or logger:
        handler.addFilter(SensitiveDataRedactionFilter())
    """

    def filter(self, record: logging.LogRecord) -> bool:
        # Un secreto partido entre plantilla y argumentos
        # («Authorization: Bearer %s», token) no lo ve ninguna de las dos
        # mitades por separado: primero se revisa el mensaje ya formateado y,
        # si contiene algo que enmascarar, se fija ya redactado (SDLC-SEC-006).
        if isinstance(record.msg, str) and record.args:
            try:
                message = record.getMessage()
            except Exception:
                message = None
            if message is not None:
                redacted = redact_text(message)
                if redacted != message:
                    record.msg, record.args = "%s", (redacted,)
                    return True
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if isinstance(record.msg, dict):
            record.msg = redact_mapping(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = redact_mapping(record.args)
            else:
                record.args = tuple(
                    redact_text(a) if isinstance(a, str) else redact_mapping(a)
                    for a in record.args
                )
        return True


def _with_filter(handler: logging.Handler) -> bool:
    if any(isinstance(f, SensitiveDataRedactionFilter) for f in handler.filters):
        return False
    handler.addFilter(SensitiveDataRedactionFilter())
    return True


def install_redaction_filter() -> int:
    """Instala el filtro en los manejadores vivos (SDLC-SEC-006).

    Un filtro en un *logger* sólo ve lo que se registra en ESE logger, no lo que
    llega propagado de sus hijos; por eso va en los *manejadores*: los del logger
    raíz, los de cualquier logger con manejadores propios (uvicorn) y
    `logging.lastResort` (lo que sale cuando nadie configuró manejadores).
    Idempotente: devuelve cuántos manejadores lo recibieron en esta llamada.
    Llamarlo DESPUÉS de configurar los manejadores del proceso.
    """
    handlers: list[logging.Handler] = list(logging.getLogger().handlers)
    for logger in list(logging.Logger.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            handlers.extend(logger.handlers)
    if logging.lastResort is not None:
        handlers.append(logging.lastResort)
    return sum(1 for h in handlers if _with_filter(h))
