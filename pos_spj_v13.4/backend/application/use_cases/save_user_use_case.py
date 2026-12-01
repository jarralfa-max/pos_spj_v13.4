"""Save user use case — single canonical route for creating/updating a user."""

from __future__ import annotations

from backend.application.configuracion.authorization import ConfiguracionAuthorizationPolicy
from backend.application.configuracion.permissions import ConfiguracionPermissions
from backend.application.commands.settings_commands import SaveUserCommand
from backend.application.dto.use_case_result import UseCaseResult
from backend.application.security.unwired_policy import unwired
from backend.application.use_cases.base_use_case import BaseUseCase
from backend.security.credentials.password_hasher import primary_password_hasher
from backend.security.credentials.password_policy import PasswordPolicy


class SaveUserUseCase(BaseUseCase[SaveUserCommand]):
    name = "SaveUserUseCase"

    def __init__(self, user_management_service, authorization=None, *,
                 password_policy: PasswordPolicy | None = None, password_hasher=None) -> None:
        self._service = user_management_service
        # SDLC-SEC-001: la contraseña llega en claro; la política y el hasher
        # primario (el mismo del login) se aplican aquí, no en la pantalla.
        self._policy = password_policy or PasswordPolicy()
        self._hasher = password_hasher
        # Auditoría de permisos 968e0bc: el permiso se revalida AQUÍ y no sólo
        # en la pantalla. Sin política cableada, falla cerrada.
        self._auth = authorization or unwired(ConfiguracionAuthorizationPolicy)

    def execute(self, command: SaveUserCommand) -> UseCaseResult:
        command.validate_context()
        self._auth.require(str(command.user_name or ""), (
            ConfiguracionPermissions.USUARIOS_EDITAR if command.user_id
            else ConfiguracionPermissions.USUARIOS_CREAR))
        password_hash = self._hash_password(command)
        user_id = self._service.save_user(
            user_id=command.user_id or None,
            username=command.username,
            name=command.full_name,
            email=command.email,
            role=command.role or command.role_id,
            branch_id=command.branch_id,
            active=command.active,
            employee_id=command.employee_id or None,
            password_hash=password_hash,
            operation_id=command.operation_id,
            actor=command.user_name or "",
        )
        return UseCaseResult(success=True, operation_id=command.operation_id, entity_id=user_id)

    def _hash_password(self, command: SaveUserCommand) -> str | None:
        """`None` = no tocar la contraseña (edición sin contraseña nueva)."""
        password = command.password or ""
        if not password.strip():
            if not command.user_id:
                raise ValueError("La contraseña es obligatoria para un usuario nuevo.")
            return None
        self._policy.validate(password, username=command.username)
        hasher = self._hasher or primary_password_hasher()
        return hasher.hash(password)
