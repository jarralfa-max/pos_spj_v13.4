"""Identidad de servicio del canal (SDLC-WA-009).

* `ServiceIdentityAuthenticator` verifica una solicitud firmada
  (`backend/shared/security/service_signature.py`): identidad y llave ACTIVE,
  ventana de tiempo, firma HMAC en tiempo constante y nonce de un solo uso
  PERSISTIDO (sobrevive a reinicios y lo comparten varios procesos). Cada
  intento queda en `service_identity_events` con su `correlation_id`.
* `ServiceIdentityAdmin` emite, rota y revoca llaves y revoca la identidad. El
  secreto vive en el almacén de secretos; la tabla sólo guarda la referencia.
* `ServiceIdentityPermissionChecker` es el `PermissionChecker` de los casos de
  uso cuando el actor es la identidad de servicio: sólo concede la lista
  explícita de permisos mínimos de esa identidad, y nada si está revocada.

El actor que los casos de uso registran es el `id` (UUIDv7) de la identidad, así
que el canal queda auditado como actor propio, revocable, y nunca como un
usuario humano.
"""

from __future__ import annotations

import hmac
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass

from backend.shared.ids import new_uuid
from backend.shared.security import service_signature as sig


class ServiceAuthenticationError(PermissionError):
    """Solicitud de servicio rechazada. `code` dice por qué (para el rastro)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ServiceActor:
    identity_id: str
    service_code: str
    key_id: str
    correlation_id: str
    permissions: frozenset[str]


class SqliteServiceIdentityRepository:
    def __init__(self, connection) -> None:
        self._conn = connection

    def identity_by_code(self, service_code: str):
        fila = self._conn.execute(
            "SELECT id, service_code, status, permissions_json FROM service_identities"
            " WHERE service_code=?", (service_code,)).fetchone()
        return None if fila is None else _identity(fila)

    def identity_by_id(self, identity_id: str):
        fila = self._conn.execute(
            "SELECT id, service_code, status, permissions_json FROM service_identities"
            " WHERE id=?", (identity_id,)).fetchone()
        return None if fila is None else _identity(fila)

    def key(self, key_id: str):
        fila = self._conn.execute(
            "SELECT identity_id, key_id, secret_ref, status FROM service_identity_keys"
            " WHERE key_id=?", (key_id,)).fetchone()
        if fila is None:
            return None
        return {"identity_id": str(fila[0]), "key_id": str(fila[1]),
                "secret_ref": str(fila[2]), "status": str(fila[3])}

    def active_keys(self, identity_id: str) -> list[str]:
        return [str(r[0]) for r in self._conn.execute(
            "SELECT key_id FROM service_identity_keys WHERE identity_id=? AND status='ACTIVE'"
            " ORDER BY created_at, key_id", (identity_id,)).fetchall()]

    def add_key(self, identity_id: str, key_id: str, secret_ref: str) -> None:
        self._conn.execute(
            "INSERT INTO service_identity_keys (id, identity_id, key_id, secret_ref)"
            " VALUES (?,?,?,?)", (new_uuid(), identity_id, key_id, secret_ref))

    def revoke_key(self, key_id: str) -> bool:
        cur = self._conn.execute(
            "UPDATE service_identity_keys SET status='REVOKED', revoked_at=datetime('now')"
            " WHERE key_id=? AND status='ACTIVE'", (key_id,))
        return cur.rowcount > 0

    def revoke_identity(self, identity_id: str, revoked_by: str) -> None:
        self._conn.execute(
            "UPDATE service_identities SET status='REVOKED', revoked_at=datetime('now'),"
            " revoked_by=? WHERE id=?", (revoked_by, identity_id))
        self._conn.execute(
            "UPDATE service_identity_keys SET status='REVOKED', revoked_at=datetime('now')"
            " WHERE identity_id=? AND status='ACTIVE'", (identity_id,))

    def consume_nonce(self, service_code: str, nonce: str, *, now: int, ttl: int) -> bool:
        """True si el nonce es nuevo (y queda registrado); False si es repetido."""
        self._conn.execute("DELETE FROM service_request_nonces WHERE expires_at <= ?", (now,))
        try:
            self._conn.execute(
                "INSERT INTO service_request_nonces (service_code, nonce, expires_at)"
                " VALUES (?,?,?)", (service_code, nonce, now + ttl))
        except sqlite3.IntegrityError:
            return False
        return True

    def record_event(self, *, service_code: str, event: str, identity_id: str | None = None,
                     key_id: str | None = None, correlation_id: str | None = None,
                     detail: str | None = None) -> None:
        self._conn.execute(
            "INSERT INTO service_identity_events"
            " (id, identity_id, service_code, event, key_id, correlation_id, detail)"
            " VALUES (?,?,?,?,?,?,?)",
            (new_uuid(), identity_id, service_code or "", event, key_id, correlation_id, detail))

    def commit(self) -> None:
        self._conn.commit()


def _identity(fila) -> dict:
    try:
        permisos = frozenset(str(p) for p in json.loads(fila[3] or "[]"))
    except (TypeError, ValueError):
        permisos = frozenset()
    return {"id": str(fila[0]), "service_code": str(fila[1]), "status": str(fila[2]),
            "permissions": permisos}


def _header(headers, nombre: str) -> str:
    valor = headers.get(nombre)
    if valor is None:
        valor = headers.get(nombre.lower())
    return str(valor or "")


class ServiceIdentityAuthenticator:
    def __init__(self, repository: SqliteServiceIdentityRepository, secret_gateway, *,
                 max_skew_seconds: int = sig.MAX_SKEW_SECONDS, clock=time.time) -> None:
        self._repo = repository
        self._secrets = secret_gateway
        self._skew = max_skew_seconds
        self._clock = clock

    def authenticate(self, *, method: str, path: str, headers, body: bytes) -> ServiceActor:
        servicio = _header(headers, sig.H_SERVICE)
        kid = _header(headers, sig.H_KEY_ID)
        marca = _header(headers, sig.H_TIMESTAMP)
        nonce = _header(headers, sig.H_NONCE)
        correlacion = _header(headers, sig.H_CORRELATION)
        firma = _header(headers, sig.H_SIGNATURE)
        try:
            actor = self._verify(method, path, body, servicio, kid, marca, nonce,
                                 correlacion, firma)
        except ServiceAuthenticationError as exc:
            self._repo.record_event(service_code=servicio, event="AUTH_REJECTED", key_id=kid or None,
                                    correlation_id=correlacion or None, detail=exc.code)
            self._repo.commit()
            raise
        self._repo.record_event(service_code=servicio, event="AUTH_OK",
                                identity_id=actor.identity_id, key_id=kid,
                                correlation_id=correlacion, detail=f"{method.upper()} {path}")
        self._repo.commit()
        return actor

    def _verify(self, method, path, body, servicio, kid, marca, nonce, correlacion, firma):
        if not (servicio and kid and marca and nonce and correlacion and firma):
            raise ServiceAuthenticationError("MISSING_HEADERS", "Faltan cabeceras de firma de servicio")
        if not marca.isdigit():
            raise ServiceAuthenticationError("BAD_TIMESTAMP", "Marca de tiempo inválida")
        ahora = int(self._clock())
        if abs(ahora - int(marca)) > self._skew:
            raise ServiceAuthenticationError("EXPIRED", "La firma venció")
        identidad = self._repo.identity_by_code(servicio)
        if identidad is None or identidad["status"] != "ACTIVE":
            raise ServiceAuthenticationError("UNKNOWN_OR_REVOKED_SERVICE",
                                             "Identidad de servicio desconocida o revocada")
        llave = self._repo.key(kid)
        if (llave is None or llave["identity_id"] != identidad["id"]
                or llave["status"] != "ACTIVE"):
            raise ServiceAuthenticationError("UNKNOWN_OR_REVOKED_KEY", "Llave desconocida o revocada")
        secreto = self._secrets.get_secret(llave["secret_ref"]) or ""
        if not secreto:
            raise ServiceAuthenticationError("SECRET_UNAVAILABLE", "Secreto de la llave no disponible")
        esperada = sig.sign(secreto, method=method, path=path, service_id=servicio, key_id=kid,
                            timestamp=marca, nonce=nonce, correlation_id=correlacion, body=body)
        if not hmac.compare_digest(esperada, firma):
            raise ServiceAuthenticationError("BAD_SIGNATURE", "Firma inválida")
        if not self._repo.consume_nonce(servicio, nonce, now=ahora, ttl=self._skew * 2):
            raise ServiceAuthenticationError("REPLAYED_NONCE", "Nonce repetido")
        return ServiceActor(identity_id=identidad["id"], service_code=servicio, key_id=kid,
                            correlation_id=correlacion, permissions=identidad["permissions"])


class ServiceIdentityAdmin:
    """Gestión de llaves. Devuelve el secreto UNA vez, al emitirlo."""

    def __init__(self, repository: SqliteServiceIdentityRepository, secret_gateway) -> None:
        self._repo = repository
        self._secrets = secret_gateway

    def issue_key(self, service_code: str, *, actor: str) -> tuple[str, str]:
        identidad = self._repo.identity_by_code(service_code)
        if identidad is None or identidad["status"] != "ACTIVE":
            raise LookupError(f"Identidad de servicio inexistente o revocada: {service_code}")
        kid = new_uuid()
        secreto = secrets.token_urlsafe(32)
        referencia = f"service_identity.{service_code}.{kid}"
        self._secrets.set_secret(referencia, secreto)
        self._repo.add_key(identidad["id"], kid, referencia)
        self._repo.record_event(service_code=service_code, event="KEY_ISSUED",
                                identity_id=identidad["id"], key_id=kid, detail=actor)
        self._repo.commit()
        return kid, secreto

    def revoke_key(self, key_id: str, *, actor: str) -> bool:
        llave = self._repo.key(key_id)
        if llave is None:
            return False
        hecho = self._repo.revoke_key(key_id)
        identidad = self._repo.identity_by_id(llave["identity_id"])
        self._repo.record_event(service_code=(identidad or {}).get("service_code", ""),
                                event="KEY_REVOKED", identity_id=llave["identity_id"],
                                key_id=key_id, detail=actor)
        self._repo.commit()
        return hecho

    def revoke_identity(self, service_code: str, *, actor: str) -> None:
        identidad = self._repo.identity_by_code(service_code)
        if identidad is None:
            raise LookupError(f"Identidad de servicio inexistente: {service_code}")
        self._repo.revoke_identity(identidad["id"], actor)
        self._repo.record_event(service_code=service_code, event="IDENTITY_REVOKED",
                                identity_id=identidad["id"], detail=actor)
        self._repo.commit()


class ServiceIdentityPermissionChecker:
    """`has_permission(actor_id, code)`: sólo la lista explícita de la identidad
    ACTIVE cuyo id es `actor_id`. Cualquier otro actor (un usuario humano) se niega."""

    def __init__(self, repository: SqliteServiceIdentityRepository) -> None:
        self._repo = repository

    def has_permission(self, user_id: str, permission_code: str) -> bool:
        identidad = self._repo.identity_by_id(str(user_id or ""))
        return bool(identidad and identidad["status"] == "ACTIVE"
                    and permission_code in identidad["permissions"])
