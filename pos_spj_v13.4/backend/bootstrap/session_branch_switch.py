"""«Cambiar sucursal» de la sesión abierta (SDLC-UI-016).

Decisiones del responsable (BACKLOG, 2026-11-02):

- cambia la sucursal OPERATIVA de la sesión; el anclaje de la estación
  (`configuraciones.sucursal_instalacion_id`) no se toca — re-anclar sigue siendo
  `SetInstallationBranchUseCase` (SDLC-ARQ-TERM-002);
- exige volver a escribir la contraseña del MISMO usuario de la sesión, con las
  reglas del login (bloqueo por intentos incluido), y si el usuario no tiene
  acceso a la sucursal destino se niega;
- se permite con un turno de caja abierto, pero no abre otro: este caso de uso
  no toca la caja.

Decisión del responsable (2026-12-08): se acepta sin `APPLICATION_CONTEXT_SWITCH`
con la condición de SDLC-ARQ-SCOPE-001: sólo en estaciones LOGISTICS, BACK_OFFICE
o ADMIN. En una estación POS (o de tipo desconocido o sin tipo) no se ofrece y se
rechaza antes de pedir la contraseña (`STATION_NOT_ALLOWED`, también auditado).

La autorización vive aquí, no en el shell: el diálogo sólo recoge la sucursal y
la contraseña. Cada intento queda en `audit_logs` (`sesion.cambiar_sucursal`),
aplicado o rechazado con su motivo. Si la anotación del cambio falla, el cambio
no se entrega (falla cerrado).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Optional

from backend.bootstrap.application_context import ApplicationContext
from backend.bootstrap.application_context_errors import (
    BranchNotFoundError,
    ContextSwitchNotAllowedError,
    WorkstationSwitchNotAllowedError,
)
from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.session")

AUDIT_ACTION = "sesion.cambiar_sucursal"
AUDIT_ENTITY = "sesion"
AUDIT_MODULE = "SEGURIDAD"
APPLIED = "APLICADO"
REJECTED = "RECHAZADO"
WRONG_PASSWORD = "WRONG_PASSWORD"
NOT_ALLOWED = "NOT_ALLOWED"
BRANCH_NOT_FOUND = "BRANCH_NOT_FOUND"
STATION_NOT_ALLOWED = "STATION_NOT_ALLOWED"

_WRONG_PASSWORD_MESSAGE = "Contraseña incorrecta."


@dataclass(frozen=True)
class BranchOption:
    id: str
    name: str


@dataclass(frozen=True)
class SwitchSessionBranchResult:
    ok: bool
    context: Optional[ApplicationContext] = None
    message: str = ""


#: user_id → sucursales activas que alcanza el usuario, `(id, nombre)`.
ReachableBranches = Callable[[str], tuple]


class SwitchSessionBranchUseCase:
    def __init__(self, *, context_service, verify_credentials, credentials_repository,
                 audit_log, commit: Callable[[], None],
                 reachable_branches: ReachableBranches) -> None:
        self._service = context_service
        self._verify = verify_credentials
        self._credentials = credentials_repository
        self._audit_log = audit_log
        self._commit = commit
        self._reachable = reachable_branches

    def switch_offered(self) -> bool:
        """¿Esta estación ofrece «Cambiar sucursal»? (LOGISTICS/BACK_OFFICE/ADMIN)."""
        return bool(self._service.session_branch_switch_allowed())

    def available_branches(self, context: ApplicationContext) -> tuple[BranchOption, ...]:
        """Sucursales a las que el usuario podría pasar (sin la actual). Vacío en
        una estación que no ofrece el cambio."""
        if not self.switch_offered():
            return ()
        return tuple(BranchOption(str(bid), str(name or ""))
                     for bid, name in self._reachable(context.user_id)
                     if str(bid) != str(context.branch_id))

    def execute(self, context: ApplicationContext, *, branch_id: str, password: str,
                workstation_id: str = "") -> SwitchSessionBranchResult:
        target = str(branch_id or "").strip()
        if not self.switch_offered():
            # Antes de la contraseña: en POS no se intenta ni cuenta para el bloqueo.
            self._record(context, target, REJECTED, STATION_NOT_ALLOWED, workstation_id)
            return SwitchSessionBranchResult(False, None,
                                             str(WorkstationSwitchNotAllowedError()))
        if not target:
            return SwitchSessionBranchResult(False, None, "Elija una sucursal.")
        if target == str(context.branch_id):
            return SwitchSessionBranchResult(True, context,
                                             f"La sesión ya opera en «{context.branch_name}».")

        if not self._password_matches(context, password, workstation_id):
            self._record(context, target, REJECTED, WRONG_PASSWORD, workstation_id)
            return SwitchSessionBranchResult(False, None, _WRONG_PASSWORD_MESSAGE)

        try:
            new_context = self._service.switch_session_branch(context, branch_id=target)
        except WorkstationSwitchNotAllowedError as exc:
            self._record(context, target, REJECTED, STATION_NOT_ALLOWED, workstation_id)
            return SwitchSessionBranchResult(False, None, str(exc))
        except ContextSwitchNotAllowedError as exc:
            self._record(context, target, REJECTED, NOT_ALLOWED, workstation_id)
            return SwitchSessionBranchResult(False, None, str(exc))
        except BranchNotFoundError as exc:
            self._record(context, target, REJECTED, BRANCH_NOT_FOUND, workstation_id)
            return SwitchSessionBranchResult(False, None, str(exc))

        self._record(context, target, APPLIED, "", workstation_id,
                     after_name=new_context.branch_name)
        logger.info("Sesión de %s pasó de %s a %s.", context.user_name,
                    context.branch_name, new_context.branch_name)
        return SwitchSessionBranchResult(
            True, new_context, f"La sesión ya opera en «{new_context.branch_name}».")

    def _password_matches(self, context: ApplicationContext, password: str,
                          workstation_id: str) -> bool:
        credentials = self._credentials.find_by_id(context.user_id)
        if credentials is None or not password:
            return False
        try:
            verified_id = self._verify.execute(username=credentials.username, password=password,
                                               workstation_id=workstation_id)
        except Exception:  # noqa: BLE001 - clave mala, cuenta bloqueada por intentos, etc.
            return False
        return str(verified_id) == str(context.user_id)

    def _record(self, context: ApplicationContext, target: str, result: str, reason: str,
                workstation_id: str, *, after_name: str = "") -> None:
        details = (f"usuario_id={context.user_id} terminal={workstation_id or '-'}"
                   f" resultado={result}")
        if reason:
            details += f" motivo={reason}"
        after = {"branch_id": target}
        if after_name:
            after["branch_name"] = after_name
        self._audit_log.record(
            action=AUDIT_ACTION, entity=AUDIT_ENTITY, entity_id=target,
            actor=str(context.user_name or context.user_id), operation_id=new_uuid(),
            details=details, module=AUDIT_MODULE,
            before={"branch_id": context.branch_id, "branch_name": context.branch_name},
            after=after, branch_id=target,
        )
        self._commit()


__all__ = [
    "AUDIT_ACTION", "STATION_NOT_ALLOWED", "BranchOption", "SwitchSessionBranchResult",
    "SwitchSessionBranchUseCase",
]
