# bootstrap/webhook_authenticator.py — SDLC-WA-016 (§8 del prompt maestro)
"""
`WebhookAuthenticator`: verificación de la firma `X-Hub-Signature-256` del
webhook de Meta, extraída tal cual de `webhook/whatsapp.py` (WA-1, SDLC-WA-002).
La registra el `WhatsAppCompositionRoot`.

Mismo contrato que antes:
- con secreto configurado, firma inválida o ausente → 403;
- sin secreto y sin el opt-in de desarrollo → 503 (fail-closed);
- sin secreto con `WA_ALLOW_UNSIGNED_WEBHOOKS` (sólo desarrollo) → pasa con
  advertencia en el log.

El secreto se lee en cada solicitud (`app_secret_provider`), no al construir:
el módulo WhatsApp del ERP puede cambiarlo en caliente.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

from whatsapp_service.middleware.hmac_validator import verify_signature

# Mismo logger que tenía el chequeo inline: las líneas del log no cambian.
logger = logging.getLogger("wa.webhook")

SIGNATURE_HEADER = "X-Hub-Signature-256"


def _settings_app_secret() -> str:
    from whatsapp_service.config import settings

    return settings.get_app_secret()


class WebhookAuthenticator:
    def __init__(self, app_secret_provider: Callable[[], str]) -> None:
        self._app_secret_provider = app_secret_provider

    @classmethod
    def from_settings(cls) -> "WebhookAuthenticator":
        """El secreto de la configuración del proceso (`config/settings.py`)."""
        return cls(_settings_app_secret)

    def rejection_status(self, body: bytes, signature_header: str,
                         client_host: str = "?") -> Optional[int]:
        """`None` si el webhook puede procesarse; si no, el código HTTP con el
        que se rechaza (403 o 503)."""
        from whatsapp_service.config.settings import (
            allow_unsigned_webhooks,
            unsigned_webhook_rejection,
        )

        app_secret = self._app_secret_provider()
        if app_secret:
            if not verify_signature(body, signature_header or "", app_secret):
                logger.warning("Firma HMAC inválida desde %s", client_host)
                return 403
            return None
        if allow_unsigned_webhooks():
            logger.warning(
                "WA_APP_SECRET no configurado; verificación de firma omitida por "
                "WA_ALLOW_UNSIGNED_WEBHOOKS (sólo máquina de desarrollo)."
            )
            return None
        # WA-1 / S4, SDLC-WA-002: sin WA_APP_SECRET no hay forma de verificar
        # que el mensaje viene realmente de Meta. Fail-closed en cualquier
        # entorno salvo el opt-in explícito de arriba.
        logger.error(unsigned_webhook_rejection("WA_APP_SECRET"))
        return 503
