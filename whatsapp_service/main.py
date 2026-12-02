# main.py — WhatsApp Microservice for SPJ POS ERP
"""
Punto de entrada del microservicio: configura el logging y arma la app con la
fábrica (`bootstrap/application_factory.py`, SDLC-WA-016).

    uvicorn main:app --host 0.0.0.0 --port 8000 --reload          (carpeta whatsapp_service)
    uvicorn whatsapp_service.main:app --host 0.0.0.0 --port 8000  (raíz del repositorio)

Instalado, lo sirve `service_host.py` (`spj_whatsapp.exe run`).
"""
from __future__ import annotations

import logging

from whatsapp_service.config.settings import LOG_LEVEL

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
# Tokens de Meta/Twilio/Mercado Pago nunca en claro en el log (SDLC-SEC-006).
from backend.security.audit.sensitive_data_redaction import install_redaction_filter  # noqa: E402

install_redaction_filter()

from whatsapp_service.bootstrap.application_factory import create_app  # noqa: E402

app = create_app()
