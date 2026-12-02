"""SDLC-WA-009: identidad de servicio del canal (tabla propia), llaves rotables,
nonces persistentes y auditoría como actor."""
from __future__ import annotations

import importlib
import sqlite3

import pytest

from backend.security.service_identity import (
    ServiceAuthenticationError,
    ServiceIdentityAdmin,
    ServiceIdentityAuthenticator,
    ServiceIdentityPermissionChecker,
    SqliteServiceIdentityRepository,
)
from backend.shared.security import service_signature as sig

NOW = 1_800_000_000


class _Secrets:
    def __init__(self):
        self.values = {}

    def set_secret(self, name, value):
        self.values[name] = value

    def get_secret(self, name):
        return self.values.get(name)


@pytest.fixture
def env(tmp_path):
    conn = sqlite3.connect(tmp_path / "erp.db")
    importlib.import_module("migrations.standalone.440_service_identities").run(conn)
    repo = SqliteServiceIdentityRepository(conn)
    secretos = _Secrets()
    admin = ServiceIdentityAdmin(repo, secretos)
    auth = ServiceIdentityAuthenticator(repo, secretos, clock=lambda: NOW)
    yield conn, repo, admin, auth
    conn.close()


def _headers(secret, kid, *, body=b"{}", path="/api/v1/pedidos", nonce=None, now=NOW,
             service="whatsapp-channel"):
    return sig.signed_headers(method="POST", path=path, body=body, service_id=service,
                              key_id=kid, secret=secret, now=now, nonce=nonce)


def test_migration_seeds_channel_identity_in_own_table(env):
    conn, repo, _admin, _auth = env
    ident = repo.identity_by_code("whatsapp-channel")
    assert ident["status"] == "ACTIVE"
    assert "DELIVERY.pedido.crear" in ident["permissions"]
    # no en usuarios
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='usuarios'").fetchone() is None
    importlib.import_module("migrations.standalone.440_service_identities").run(conn)  # idempotente
    assert conn.execute("SELECT COUNT(*) FROM service_identities").fetchone()[0] == 1


def test_valid_signed_request_authenticates_as_service_actor(env):
    conn, repo, admin, auth = env
    kid, secret = admin.issue_key("whatsapp-channel", actor="admin-1")
    actor = auth.authenticate(method="POST", path="/api/v1/pedidos",
                              headers=_headers(secret, kid), body=b"{}")
    assert actor.identity_id == repo.identity_by_code("whatsapp-channel")["id"]
    assert actor.correlation_id
    eventos = [r[0] for r in conn.execute("SELECT event FROM service_identity_events")]
    assert "KEY_ISSUED" in eventos and "AUTH_OK" in eventos


def test_tampered_body_rejected(env):
    _conn, _repo, admin, auth = env
    kid, secret = admin.issue_key("whatsapp-channel", actor="a")
    with pytest.raises(ServiceAuthenticationError) as exc:
        auth.authenticate(method="POST", path="/api/v1/pedidos",
                          headers=_headers(secret, kid, body=b"{}"), body=b'{"x":1}')
    assert exc.value.code == "BAD_SIGNATURE"


def test_replay_rejected_even_after_restart(env, tmp_path):
    conn, repo, admin, auth = env
    kid, secret = admin.issue_key("whatsapp-channel", actor="a")
    h = _headers(secret, kid, nonce="fixed")
    auth.authenticate(method="POST", path="/api/v1/pedidos", headers=h, body=b"{}")
    # Un autenticador nuevo (proceso reiniciado) sobre la misma base
    otro = ServiceIdentityAuthenticator(SqliteServiceIdentityRepository(conn),
                                        admin._secrets, clock=lambda: NOW)
    with pytest.raises(ServiceAuthenticationError) as exc:
        otro.authenticate(method="POST", path="/api/v1/pedidos", headers=h, body=b"{}")
    assert exc.value.code == "REPLAYED_NONCE"


def test_expired_timestamp_rejected(env):
    _conn, _repo, admin, auth = env
    kid, secret = admin.issue_key("whatsapp-channel", actor="a")
    with pytest.raises(ServiceAuthenticationError) as exc:
        auth.authenticate(method="POST", path="/api/v1/pedidos",
                          headers=_headers(secret, kid, now=NOW - 1000), body=b"{}")
    assert exc.value.code == "EXPIRED"


def test_rotation_two_active_keys_then_revoke_old(env):
    _conn, _repo, admin, auth = env
    kid1, s1 = admin.issue_key("whatsapp-channel", actor="a")
    kid2, s2 = admin.issue_key("whatsapp-channel", actor="a")
    auth.authenticate(method="POST", path="/p", headers=_headers(s1, kid1, path="/p"), body=b"{}")
    auth.authenticate(method="POST", path="/p", headers=_headers(s2, kid2, path="/p"), body=b"{}")
    admin.revoke_key(kid1, actor="a")
    with pytest.raises(ServiceAuthenticationError) as exc:
        auth.authenticate(method="POST", path="/p", headers=_headers(s1, kid1, path="/p"),
                          body=b"{}")
    assert exc.value.code == "UNKNOWN_OR_REVOKED_KEY"


def test_revoked_identity_rejected_and_loses_permissions(env):
    _conn, repo, admin, auth = env
    kid, secret = admin.issue_key("whatsapp-channel", actor="a")
    ident = repo.identity_by_code("whatsapp-channel")
    checker = ServiceIdentityPermissionChecker(repo)
    assert checker.has_permission(ident["id"], "DELIVERY.pedido.crear")
    assert not checker.has_permission(ident["id"], "DELIVERY.pedido.cancelar")
    admin.revoke_identity("whatsapp-channel", actor="a")
    assert not checker.has_permission(ident["id"], "DELIVERY.pedido.crear")
    with pytest.raises(ServiceAuthenticationError):
        auth.authenticate(method="POST", path="/api/v1/pedidos",
                          headers=_headers(secret, kid), body=b"{}")


def test_rejections_are_audited(env):
    conn, _repo, _admin, auth = env
    with pytest.raises(ServiceAuthenticationError):
        auth.authenticate(method="POST", path="/p", headers={}, body=b"")
    fila = conn.execute("SELECT event, detail FROM service_identity_events").fetchone()
    assert fila == ("AUTH_REJECTED", "MISSING_HEADERS")
