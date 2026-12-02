"""SDLC-WA-034: el registro por WhatsApp muestra el aviso simplificado `AP-WA-v1`,
exige «Acepto», crea al cliente con el caso de uso de Clientes, guarda la versión en
el consentimiento `PRIVACY_NOTICE` y vincula la identidad del canal. Razón social y
enlace vienen de la empresa; sin ellos no hay aviso ni registro.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.application.use_cases.configuracion.company_branch_use_cases import (
    SaveCompanyProfileUseCase,
)
from backend.application.whatsapp_channel.workflow import WhatsAppChannelWorkflow
from backend.security.service_identity import ServiceIdentityAdmin, SqliteServiceIdentityRepository
from backend.shared.ids import new_uuid
from backend.shared.security import service_signature as sig


class _Secrets:
    def __init__(self):
        self.values = {}

    def set_secret(self, name, value):
        self.values[name] = value

    def get_secret(self, name):
        return self.values.get(name)


class _Allow:
    def require(self, *_a, **_k):
        return None


@pytest.fixture(scope="module")
def template():
    from migrations import engine

    conn = sqlite3.connect(":memory:")
    engine.up(conn)
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def env(template, tmp_path):
    conn = sqlite3.connect(tmp_path / "erp.db", check_same_thread=False)
    template.backup(conn)
    conn.row_factory = sqlite3.Row
    secretos = _Secrets()
    kid, secret = ServiceIdentityAdmin(SqliteServiceIdentityRepository(conn), secretos).issue_key(
        "whatsapp-channel", actor="test")
    app = create_app()
    app.state.whatsapp_channel_workflow = WhatsAppChannelWorkflow(conn, secretos)
    yield conn, TestClient(app), kid, secret
    conn.close()


def _configurar_empresa(conn, enlace="https://carnes.example/aviso"):
    SaveCompanyProfileUseCase(conn, authorization=_Allow()).execute(
        legal_name="Carnes San Pedro SA de CV", default_currency="MXN",
        default_timezone="America/Mexico_City", default_locale="es-MX",
        privacy_notice_url=enlace)


def _firmado(client, method, path, kid, secret, payload=None):
    body = json.dumps(payload).encode() if payload is not None else b""
    headers = sig.signed_headers(method=method, path=path, body=body,
                                 service_id="whatsapp-channel", key_id=kid, secret=secret)
    if payload is not None:
        headers["Content-Type"] = "application/json"
        return client.post(path, content=body, headers=headers)
    return client.get(path, headers=headers)


def _registro(**extra):
    return {"operation_id": new_uuid(), "telefono": "5215512345678", "nombre": "Ana López",
            "direccion": "Av. Juárez 10, Centro", "aviso_version": "AP-WA-v1",
            "acepta_aviso": True, **extra}


def test_notice_comes_from_company_configuration(env):
    conn, client, kid, secret = env
    resp = _firmado(client, "GET", "/api/v1/clientes/aviso-privacidad", kid, secret)
    assert resp.status_code == 422, resp.text          # sin razón social/enlace: no hay aviso
    _configurar_empresa(conn)
    data = _firmado(client, "GET", "/api/v1/clientes/aviso-privacidad", kid, secret).json()
    assert data["version"] == "AP-WA-v1"
    assert data["vigente_desde"] == "2026-12-01"
    assert data["texto"].startswith("Carnes San Pedro SA de CV usará tu nombre")
    assert "https://carnes.example/aviso" in data["texto"]


def test_accepted_registration_creates_customer_consent_and_identity_link(env):
    conn, client, kid, secret = env
    _configurar_empresa(conn)
    resp = _firmado(client, "POST", "/api/v1/clientes/registro", kid, secret, _registro())
    assert resp.status_code == 200, resp.text
    cliente = resp.json()["cliente_id"]
    assert conn.execute("SELECT display_name FROM customers WHERE id=?",
                        (cliente,)).fetchone()[0] == "Ana López"
    consentimiento = conn.execute(
        "SELECT status, channel, evidence_reference FROM customer_consents"
        " WHERE customer_id=? AND consent_type='PRIVACY_NOTICE'", (cliente,)).fetchone()
    assert consentimiento["status"] == "GRANTED"
    assert consentimiento["channel"] == "WHATSAPP"
    assert consentimiento["evidence_reference"].startswith("AP-WA-v1|vigente desde 2026-12-01")
    vinculo = conn.execute("SELECT customer_id, identity_status FROM whatsapp_identities"
                           " WHERE wa_id='5215512345678'").fetchone()
    assert vinculo["customer_id"] == cliente and vinculo["identity_status"] == "RESOLVED"
    assert conn.execute("SELECT COUNT(*) FROM customer_addresses WHERE customer_id=?",
                        (cliente,)).fetchone()[0] == 1
    # Ya no se inserta en el maestro legacy `clientes`.
    assert conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0] == 0


def test_without_acceptance_nothing_is_saved(env):
    conn, client, kid, secret = env
    _configurar_empresa(conn)
    resp = _firmado(client, "POST", "/api/v1/clientes/registro", kid, secret,
                    _registro(acepta_aviso=False))
    assert resp.status_code == 400
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM customer_consents").fetchone()[0] == 0


def test_stale_notice_version_is_rejected(env):
    conn, client, kid, secret = env
    _configurar_empresa(conn)
    resp = _firmado(client, "POST", "/api/v1/clientes/registro", kid, secret,
                    _registro(aviso_version="AP-WA-v0"))
    assert resp.status_code == 400
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0


def test_retry_with_same_operation_is_idempotent(env):
    conn, client, kid, secret = env
    _configurar_empresa(conn)
    payload = _registro()
    uno = _firmado(client, "POST", "/api/v1/clientes/registro", kid, secret, payload).json()
    dos = _firmado(client, "POST", "/api/v1/clientes/registro", kid, secret, payload).json()
    assert uno["cliente_id"] == dos["cliente_id"]
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM customer_consents").fetchone()[0] == 1


def test_company_profile_rejects_non_http_notice_link(env):
    conn, _client, _kid, _secret = env
    from backend.domain.settings.exceptions import ConfigurationInvalidValueError
    with pytest.raises(ConfigurationInvalidValueError):
        _configurar_empresa(conn, enlace="carnes.example/aviso")
