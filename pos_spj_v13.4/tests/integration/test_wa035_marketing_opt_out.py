"""SDLC-WA-035: la baja por WhatsApp es SÓLO de marketing, se registra por el caso
de uso de Privacidad (retira MARKETING, audita) y es idempotente; «ALTA» la revierte.
El canal pregunta el estado antes de mandar marketing."""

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

TEL = "5215598765432"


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
    SaveCompanyProfileUseCase(conn, authorization=_Allow()).execute(
        legal_name="Carnes SA", default_currency="MXN", default_timezone="America/Mexico_City",
        default_locale="es-MX", privacy_notice_url="https://carnes.example/aviso")
    yield conn, TestClient(app), kid, secret
    conn.close()


def _firmado(client, method, path, kid, secret, payload=None):
    body = json.dumps(payload).encode() if payload is not None else b""
    headers = sig.signed_headers(method=method, path=path, body=body,
                                 service_id="whatsapp-channel", key_id=kid, secret=secret)
    if payload is not None:
        headers["Content-Type"] = "application/json"
        return client.post(path, content=body, headers=headers)
    return client.get(path, headers=headers)


def _registrar(client, kid, secret):
    resp = _firmado(client, "POST", "/api/v1/clientes/registro", kid, secret, {
        "operation_id": new_uuid(), "telefono": TEL, "nombre": "Luis Pérez",
        "aviso_version": "AP-WA-v1", "acepta_aviso": True})
    assert resp.status_code == 200, resp.text
    return resp.json()["cliente_id"]


def _estado(client, kid, secret):
    path = f"/api/v1/clientes/promociones/estado?telefono={TEL}"
    return _firmado(client, "GET", path, kid, secret).json()


def test_opt_out_withdraws_only_marketing_and_is_audited(env):
    conn, client, kid, secret = env
    cliente = _registrar(client, kid, secret)
    alta = _firmado(client, "POST", "/api/v1/clientes/promociones/alta", kid, secret,
                    {"operation_id": new_uuid(), "telefono": TEL})
    assert alta.json()["marketing_permitido"] is True
    assert _estado(client, kid, secret)["marketing_permitido"] is True

    baja = _firmado(client, "POST", "/api/v1/clientes/promociones/baja", kid, secret,
                    {"operation_id": new_uuid(), "telefono": TEL, "origen": "BAJA"})
    assert baja.status_code == 200, baja.text
    assert _estado(client, kid, secret)["marketing_permitido"] is False
    estados = dict(conn.execute(
        "SELECT consent_type, status FROM customer_consents WHERE customer_id=?"
        " ORDER BY created_at", (cliente,)).fetchall())
    assert estados["MARKETING"] == "WITHDRAWN"
    assert estados["PRIVACY_NOTICE"] == "GRANTED"          # el aviso no se toca
    assert "WHATSAPP" not in estados                       # transaccionales siguen
    auditado = conn.execute(
        "SELECT COUNT(*) FROM customer_privacy_audit_log WHERE customer_id=?"
        " AND action LIKE '%WITHDRAWN%'", (cliente,)).fetchone()[0]
    assert auditado == 1


def test_opt_out_without_prior_consent_records_refusal_once(env):
    conn, client, kid, secret = env
    cliente = _registrar(client, kid, secret)
    for _ in range(2):
        resp = _firmado(client, "POST", "/api/v1/clientes/promociones/baja", kid, secret,
                        {"operation_id": new_uuid(), "telefono": TEL})
        assert resp.status_code == 200, resp.text
    filas = conn.execute("SELECT status FROM customer_consents WHERE customer_id=?"
                         " AND consent_type='MARKETING'", (cliente,)).fetchall()
    assert [f[0] for f in filas] == ["WITHDRAWN"]


def test_unregistered_number_never_gets_marketing(env):
    _conn, client, kid, secret = env
    assert _estado(client, kid, secret) == {"registrado": False, "marketing_permitido": False}
    resp = _firmado(client, "POST", "/api/v1/clientes/promociones/baja", kid, secret,
                    {"operation_id": new_uuid(), "telefono": TEL})
    assert resp.status_code == 200 and resp.json()["registrado"] is False
