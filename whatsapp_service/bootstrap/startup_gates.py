# bootstrap/startup_gates.py — WA-1 / SDLC-WA-002, extraído de main.py en SDLC-WA-016
"""
Chequeos de arranque que corren ANTES de abrir la base del ERP.

Vivían en `main.py`; se movieron aquí para que `bootstrap/lifecycle.py` los
use sin importar `main` (rompía el ciclo `lifecycle → main → lifecycle`).
El logger sigue siendo `wa.main` para que las líneas del log de arranque no
cambien para quien opera el servicio.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("wa.main")


def assert_production_secrets_configured() -> None:
    """Aborta el arranque si faltan secretos críticos en producción.

    Antes de WA-1 (whatsapp_security_audit.md, §2/S4) no existía ningún
    chequeo de arranque que exigiera `WA_APP_SECRET`/`WA_INTERNAL_API_KEY`/etc.
    en producción — el proyecto ya tenía este patrón para escrituras SQLite
    (`erp/bridge.py::_assert_sqlite_write_allowed`). Es una función suelta
    para poder probarla sin levantar la app ni la base.

    Sin `MP_ACCESS_TOKEN` configurado, MercadoPago no está en uso, así que no
    se exige `MP_WEBHOOK_SECRET` en ese caso.
    """
    from whatsapp_service.config import settings

    if not settings.is_production():
        return

    required = {
        "WA_ACCESS_TOKEN (get_meta_access_token)": settings.get_meta_access_token(),
        "WA_PHONE_NUMBER_ID (get_meta_phone_number_id)": settings.get_meta_phone_number_id(),
        "WA_VERIFY_TOKEN (get_verify_token)": settings.get_verify_token(),
        "WA_APP_SECRET (get_app_secret)": settings.get_app_secret(),
        "WA_INTERNAL_API_KEY (get_internal_api_key)": settings.get_internal_api_key(),
    }
    if settings.get_mp_access_token():
        required["MP_WEBHOOK_SECRET (get_mp_webhook_secret)"] = settings.get_mp_webhook_secret()

    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(
            "No se puede arrancar en producción: faltan secretos críticos de "
            "seguridad del canal WhatsApp: " + ", ".join(missing) + ". "
            "Configúralos desde el módulo WhatsApp (BD, configuraciones.wa_*) "
            "o variables de entorno antes de reintentar el arranque."
        )


def log_webhook_security_status() -> None:
    """SDLC-WA-002: deja en el log de arranque si se aceptan webhooks sin firma."""
    from whatsapp_service.config.settings import describe_webhook_security

    status = describe_webhook_security()
    allowed = status["unsigned_allowed"]
    logger.log(
        logging.WARNING if allowed else logging.INFO,
        "Firma de webhooks: entorno=%s instalado=%s webhooks_sin_firma=%s",
        status["env"],
        "sí" if status["installed"] else "no",
        "permitido" if allowed else "bloqueado",
    )
    if status["unrecognized_env_value"]:
        logger.warning(
            "APP_ENV/ENVIRONMENT con valor no reconocido (%r); se trata como %s.",
            status["unrecognized_env_value"], status["env"],
        )
    if status["opt_in_ignored_reason"]:
        logger.warning(
            "WA_ALLOW_UNSIGNED_WEBHOOKS se ignoró por %s.",
            status["opt_in_ignored_reason"],
        )
