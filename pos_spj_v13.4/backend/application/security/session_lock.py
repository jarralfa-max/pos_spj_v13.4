"""Bloqueo de pantalla por inactividad y vencimiento de la sesión (SDLC-ARQ-SESS-002).

Antes el TTL de 8 h de `SessionManager` nunca se hacía cumplir (`touch` y
`get_active_session` no tenían llamador) y no existía bloqueo: una caja
desatendida quedaba operable a nombre del cajero indefinidamente.

- `SessionLockService` decide, en cada pasada del shell, si la sesión sigue
  activa, si toca bloquearla por inactividad o si ya venció. Desbloquear exige
  la contraseña del MISMO usuario de la sesión, verificada con las reglas del
  login (bloqueo por intentos incluido: adivinar desde la pantalla bloqueada
  cuenta igual que en el login). Bloquear no toca la caja ni el turno.
- `SessionLockSettings` lee y guarda los minutos de inactividad: parámetro
  gobernado `security.session.idle_lock_minutes` (30 por omisión; decisión del
  responsable 2026-11-02), editable en Configuración con
  `CONFIGURACION.sesion.editar`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from backend.application.configuracion.permissions import ConfiguracionPermissions
from backend.application.settings.configuration_reader import ConfigurationReader
from backend.application.settings.governance import GovernedSettingsWriter
from backend.domain.settings.enums import ScopeType
from backend.security.authentication.errors import AuthenticationFailedError
from backend.security.sessions.user_session import SessionStatus
from backend.shared.ids import is_uuidv7, new_uuid

logger = logging.getLogger("spj.session")

IDLE_LOCK_MINUTES_KEY = "security.session.idle_lock_minutes"
DEFAULT_IDLE_LOCK_MINUTES = 30

_WRONG_PASSWORD = "Contraseña incorrecta."


class SessionLockState(str, Enum):
    ACTIVE = "ACTIVE"
    LOCKED = "LOCKED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True)
class UnlockResult:
    ok: bool
    state: SessionLockState
    message: str = ""


class SessionLockSettings:
    def __init__(self, connection) -> None:
        self._conn = connection

    def idle_minutes(self, workstation_id: str | None = None) -> int:
        context = {ScopeType.WORKSTATION: workstation_id} if is_uuidv7(workstation_id or "") else None
        try:
            value = ConfigurationReader(self._conn).get(IDLE_LOCK_MINUTES_KEY, context=context)
            minutes = int(value)
        except Exception:  # noqa: BLE001 - un parámetro ilegible no deja la caja sin bloqueo
            logger.exception("No se pudo leer %s; rige el valor de omisión.", IDLE_LOCK_MINUTES_KEY)
            return DEFAULT_IDLE_LOCK_MINUTES
        return minutes if minutes > 0 else DEFAULT_IDLE_LOCK_MINUTES


class SaveSessionLockSettingsUseCase:
    """Guarda los minutos de inactividad (ámbito global). Permiso en backend."""

    def __init__(self, connection, *, authorization) -> None:
        self._conn = connection
        self._authorization = authorization

    def execute(self, *, minutes: int, actor_user_id: str | None = None,
                operation_id: str | None = None) -> bool:
        actor = self._authorization.require(ConfiguracionPermissions.SESION_EDITAR,
                                            claimed_actor=actor_user_id)
        writer = GovernedSettingsWriter(self._conn)
        try:
            changed = writer.stage({IDLE_LOCK_MINUTES_KEY: int(minutes)}, actor_user_id=actor,
                                   reason="Configuración → Usuarios y roles → Sesión",
                                   operation_id=operation_id or new_uuid())
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        writer.publish()
        return bool(changed)


class SessionLockService:
    """Ciclo de vida visible de una sesión abierta: activa, bloqueada, vencida."""

    def __init__(self, *, session_manager, verify_credentials, credentials_repository,
                 idle_minutes) -> None:
        self._sessions = session_manager
        self._verify = verify_credentials
        self._credentials = credentials_repository
        self._idle_minutes = idle_minutes

    def idle_minutes(self) -> int:
        return int(self._idle_minutes())

    def record_activity(self, session_id: str, *, now: datetime | None = None) -> None:
        self._sessions.touch(session_id, now=now)

    def evaluate(self, session_id: str, *, now: datetime | None = None) -> SessionLockState:
        """Bloquea si pasó el tiempo de inactividad; informa si venció."""
        now = now or datetime.now(timezone.utc)
        status = self._sessions.status(session_id, now=now)
        if status is SessionStatus.LOCKED:
            return SessionLockState.LOCKED
        if status is not SessionStatus.ACTIVE:
            return SessionLockState.EXPIRED
        session = self._sessions.find(session_id)
        if now - session.last_activity_at >= timedelta(minutes=self.idle_minutes()):
            self._sessions.lock(session_id, now=now)
            logger.info("Sesión bloqueada por inactividad: %s", session.user_id)
            return SessionLockState.LOCKED
        return SessionLockState.ACTIVE

    def lock(self, session_id: str, *, now: datetime | None = None) -> SessionLockState:
        """Bloqueo a petición del usuario («Bloquear sesión»)."""
        if self._sessions.lock(session_id, now=now) is not None:
            return SessionLockState.LOCKED
        return self.evaluate(session_id, now=now)

    def unlock(self, session_id: str, *, password: str, workstation_id: str = "",
               now: datetime | None = None) -> UnlockResult:
        now = now or datetime.now(timezone.utc)
        status = self._sessions.status(session_id, now=now)
        if status is not SessionStatus.LOCKED:
            state = SessionLockState.ACTIVE if status is SessionStatus.ACTIVE \
                else SessionLockState.EXPIRED
            return UnlockResult(state is SessionLockState.ACTIVE, state,
                                "" if state is SessionLockState.ACTIVE
                                else "La sesión venció. Inicie sesión de nuevo.")
        session = self._sessions.find(session_id)
        credentials = self._credentials.find_by_id(session.user_id)
        if credentials is None:
            return UnlockResult(False, SessionLockState.LOCKED, _WRONG_PASSWORD)
        try:
            verified_id = self._verify.execute(username=credentials.username, password=password,
                                               workstation_id=workstation_id, now=now)
        except AuthenticationFailedError:
            return UnlockResult(False, SessionLockState.LOCKED, _WRONG_PASSWORD)
        except Exception as exc:  # noqa: BLE001 - cuenta bloqueada por intentos, etc.
            return UnlockResult(False, SessionLockState.LOCKED, str(exc) or _WRONG_PASSWORD)
        if str(verified_id) != str(session.user_id):
            return UnlockResult(False, SessionLockState.LOCKED, _WRONG_PASSWORD)
        if self._sessions.unlock(session_id, now=now) is None:
            return UnlockResult(False, SessionLockState.EXPIRED,
                                "La sesión venció. Inicie sesión de nuevo.")
        return UnlockResult(True, SessionLockState.ACTIVE)


def build_session_lock_service(connection, *, session_manager,
                               workstation_id: str = "") -> SessionLockService:
    from backend.security.authentication.user_credentials import SqliteUserCredentialsRepository
    from backend.security.authentication.verify_authorizer_credentials_use_case import (
        build_authorizer_credentials_verifier,
    )

    settings = SessionLockSettings(connection)
    return SessionLockService(
        session_manager=session_manager,
        verify_credentials=build_authorizer_credentials_verifier(connection),
        credentials_repository=SqliteUserCredentialsRepository(connection),
        idle_minutes=lambda: settings.idle_minutes(workstation_id),
    )


__all__ = [
    "DEFAULT_IDLE_LOCK_MINUTES", "IDLE_LOCK_MINUTES_KEY", "SaveSessionLockSettingsUseCase",
    "SessionLockService", "SessionLockSettings", "SessionLockState", "UnlockResult",
    "build_session_lock_service",
]
