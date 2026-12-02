"""SDLC-SEC-006 — el filtro de redacción está instalado y enmascara tokens.

`SensitiveDataRedactionFilter` existía pero ningún manejador de logging lo
instalaba, y su patrón no enmascaraba `Bearer <token>` en texto libre, los
Access Tokens de Mercado Pago (`APP_USR-…`/`TEST-…`) ni las cabeceras de firma.
"""
from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest

from backend.security.audit.sensitive_data_redaction import (
    SensitiveDataRedactionFilter,
    install_redaction_filter,
    redact_text,
)

APP_ROOT = Path(__file__).resolve().parents[3]
REPO_ROOT = APP_ROOT.parent

_MP_TOKEN = "APP_USR-1234567890123456-112233-abcdef0123456789abcdef0123456789-987654321"
_MP_TEST = "TEST-1234567890123456-112233-abcdef0123456789abcdef0123456789-987654321"


@pytest.mark.parametrize("texto, secreto", [
    ("GET /v1/payments Authorization: Bearer abc.DEF-123_xyz", "abc.DEF-123_xyz"),
    ("headers={'Authorization': 'Bearer abc.DEF-123_xyz'}", "abc.DEF-123_xyz"),
    ("reintento con bearer eyJhbGciOi.payload.firma", "eyJhbGciOi.payload.firma"),
    ("url=https://api/x?access_token=tok123secret&x=1", "tok123secret"),
    (f"credencial {_MP_TOKEN} rechazada", _MP_TOKEN[8:]),
    (f"sandbox {_MP_TEST}", _MP_TEST[5:]),
    ("x-signature: ts=1700000000,v1=deadbeefcafe", "deadbeefcafe"),
    ("X-Hub-Signature-256: sha256=0123abcd9876", "0123abcd9876"),
])
def test_redact_text_enmascara_tokens(texto, secreto):
    salida = redact_text(texto)
    assert secreto not in salida
    assert "***REDACTED***" in salida


def test_texto_comun_no_se_toca():
    texto = "Venta TEST-1 cobrada; total 120.50; folio APP-9"
    assert redact_text(texto) == texto


def _limpiar_raiz(antes):
    root = logging.getLogger()
    for h in list(root.handlers):
        if h not in antes:
            root.removeHandler(h)
            h.close()


def test_el_log_de_escritorio_sale_enmascarado(tmp_path):
    from frontend.desktop.logging_setup import configure_logging

    root = logging.getLogger()
    antes = list(root.handlers)
    try:
        configure_logging(tmp_path)
        logging.getLogger("spj.payments.http").error(
            "respuesta 401 con Authorization: Bearer %s", "abc.DEF-123_xyz")
        for h in root.handlers:
            h.flush()
    finally:
        _limpiar_raiz(antes)
    contenido = (tmp_path / "spj_pos.log").read_text(encoding="utf-8")
    assert "respuesta 401" in contenido
    assert "abc.DEF-123_xyz" not in contenido


def test_install_es_idempotente_y_cubre_lastresort():
    handler = logging.StreamHandler()
    logger = logging.getLogger("spj.test.sec006")
    logger.addHandler(handler)
    try:
        install_redaction_filter()
        install_redaction_filter()
        propios = [f for f in handler.filters if isinstance(f, SensitiveDataRedactionFilter)]
        assert len(propios) == 1
        assert any(isinstance(f, SensitiveDataRedactionFilter)
                   for f in logging.lastResort.filters)
    finally:
        logger.removeHandler(handler)


def _llama_install(path: Path, funcion: str | None) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodos = [tree]
    if funcion:
        nodos = [n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == funcion]
        assert nodos, f"{path}: no existe {funcion}()"
    for raiz in nodos:
        for n in ast.walk(raiz):
            if isinstance(n, ast.Call):
                nombre = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
                if nombre == "install_redaction_filter":
                    return True
    return False


@pytest.mark.parametrize("ruta, funcion", [
    (APP_ROOT / "frontend" / "desktop" / "logging_setup.py", "configure_logging"),
    (APP_ROOT / "backend" / "api" / "service_host.py", "_configure_logging"),
    (APP_ROOT / "backend" / "api" / "central_app.py", "_from_environment"),
    (REPO_ROOT / "whatsapp_service" / "service_host.py", "_configure_logging"),
    (REPO_ROOT / "whatsapp_service" / "main.py", None),
])
def test_cada_punto_de_entrada_instala_el_filtro(ruta, funcion):
    assert _llama_install(ruta, funcion)
