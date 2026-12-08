import pytest
from fastapi import HTTPException

from backend.api.mobile_session import (
    MobileIdentity, MobileSessionTokenService,
)


class Verifier:
    def authenticate_mobile(self, username, password, device_id):
        if (username, password) != ("buyer", "secret"):
            return None
        return MobileIdentity(
            "01900000-0000-7000-8000-000000000001", "Comprador",
            "01900000-0000-7000-8000-000000000002", "Centro",
            "01900000-0000-7000-8000-000000000003", "Almacén",
            device_id, ("LOGISTICA.embarque.crear", "LOGISTICA.contenedor.escanear"))


def test_mobile_session_is_signed_and_contains_canonical_context():
    service = MobileSessionTokenService(b"s" * 32, Verifier())
    token, identity = service.login("buyer", "secret", "device")
    assert service.verify(token) == identity
    with pytest.raises(HTTPException):
        service.verify(token[:-1] + ("a" if token[-1] != "a" else "b"))


def test_mobile_login_rejects_invalid_credentials():
    service = MobileSessionTokenService(b"s" * 32, Verifier())
    with pytest.raises(HTTPException) as error:
        service.login("buyer", "wrong", "device")
    assert error.value.status_code == 401


class _Grants:
    """Doble de `GrantRevalidator`: versión de concesiones + re-resolución."""

    def __init__(self):
        self.version = 0
        self.permissions: tuple[str, ...] | None = ("LOGISTICA.embarque.crear",
                                                    "LOGISTICA.contenedor.escanear")
        self.revalidated = 0

    def grant_version(self):
        return self.version

    def revalidate(self, identity):
        self.revalidated += 1
        if self.permissions is None:
            return None
        return MobileIdentity(identity.user_id, identity.display_name, identity.branch_id,
                              identity.branch_name, identity.warehouse_id,
                              identity.warehouse_name, identity.device_id, self.permissions)


def test_unchanged_grants_do_not_revalidate_the_token():
    """SDLC-ARQ-OFF-002: sin cambios de concesiones el token vale tal cual."""
    grants = _Grants()
    service = MobileSessionTokenService(b"s" * 32, Verifier(), grants=grants)
    token, identity = service.login("buyer", "secret", "device")
    assert service.verify(token) == identity
    assert grants.revalidated == 0


def test_revoked_mobile_user_is_rejected_before_the_token_expires():
    """SDLC-ARQ-OFF-002: antes el token cargaba la fotografía de permisos 15 min
    sin preguntar por revocaciones; ahora la versión de concesiones se compara
    en CADA petición y una cuenta revocada responde 401 de inmediato."""
    grants = _Grants()
    service = MobileSessionTokenService(b"s" * 32, Verifier(), grants=grants)
    token, _ = service.login("buyer", "secret", "device")
    grants.version += 1
    grants.permissions = None
    with pytest.raises(HTTPException) as error:
        service.verify(token)
    assert error.value.status_code == 401


def test_removed_permission_drops_from_the_live_mobile_session():
    grants = _Grants()
    service = MobileSessionTokenService(b"s" * 32, Verifier(), grants=grants)
    token, _ = service.login("buyer", "secret", "device")
    grants.version += 1
    grants.permissions = ("LOGISTICA.contenedor.escanear",)
    assert service.verify(token).permissions == ("LOGISTICA.contenedor.escanear",)


def test_unreadable_grant_version_fails_closed():
    class _Broken(_Grants):
        def grant_version(self):
            raise RuntimeError("db")

    grants = _Grants()
    service = MobileSessionTokenService(b"s" * 32, Verifier(), grants=grants)
    token, _ = service.login("buyer", "secret", "device")
    service._grants = _Broken()
    with pytest.raises(HTTPException) as error:
        service.verify(token)
    assert error.value.status_code == 503
