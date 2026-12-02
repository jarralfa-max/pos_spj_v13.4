"""Identidades de servicio (SDLC-WA-009): quién llama al ERP cuando no es una persona."""

from backend.security.service_identity.service_identity import (
    ServiceActor,
    ServiceAuthenticationError,
    ServiceIdentityAdmin,
    ServiceIdentityAuthenticator,
    ServiceIdentityPermissionChecker,
    SqliteServiceIdentityRepository,
)

__all__ = [
    "ServiceActor",
    "ServiceAuthenticationError",
    "ServiceIdentityAdmin",
    "ServiceIdentityAuthenticator",
    "ServiceIdentityPermissionChecker",
    "SqliteServiceIdentityRepository",
]
