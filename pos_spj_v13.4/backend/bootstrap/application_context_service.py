"""ApplicationContextService — SHELL-6 §20.

The only sanctioned way to change the active branch: request → validate
permission → validate no open operations → resolve the new branch →
rebuild the context → emit events. Nothing else mutates
`container.sucursal_id`/`container.sucursal_nombre` directly (§20's
explicit prohibition) — a caller that wants a different branch calls
`change_branch()` and gets back a brand-new, immutable `ApplicationContext`.

Steps 5-8 of §20's flow ("invalidar cachés", "actualizar queries",
"reconstruir navegación", "notificar vistas") are the *consumers'*
responsibility, not this service's: they happen by subscribing to the
`APPLICATION_CONTEXT_CHANGED`/`NAVIGATION_CONTEXT_REBUILT` events this
service emits, once a query layer (SHELL-9) and navigation layer (SHELL-12)
exist to actually subscribe. This service's contract ends at "return a
valid new context, having emitted the canonical events."

Dependencies are injected as plain callables (ports), not concrete
repositories — matching every other SHELL-1/2 service in this codebase —
so this is fully unit-testable without a database, and the real
`PermissionQueryService`/`FeatureFlagService`/branch-lookup wiring happens
once this gets connected to the live app.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from backend.bootstrap.application_context import ApplicationContext, FeatureContext
from backend.bootstrap.application_context_errors import (
    BranchNotFoundError,
    ContextSwitchNotAllowedError,
    WorkstationSwitchNotAllowedError,
)
from backend.bootstrap.application_context_events import (
    APPLICATION_CONTEXT_CHANGED,
    APPLICATION_CONTEXT_CHANGING,
    NAVIGATION_CONTEXT_REBUILT,
)
from backend.bootstrap.permission_evaluator import PermissionEvaluator

PERMISSION_APPLICATION_CONTEXT_SWITCH = "APPLICATION_CONTEXT_SWITCH"

AuditSink = Callable[[str, dict], None]


@dataclass(frozen=True)
class BranchLookupResult:
    id: str
    name: str


BranchResolver = Callable[[str], Optional[BranchLookupResult]]
PermissionsLoader = Callable[[str, str], frozenset]
FeatureFlagsLoader = Callable[[str], dict]
OpenOperationsChecker = Callable[[], bool]
#: (user_id, branch_id) → ¿algún rol del usuario cubre esa sucursal? (Fase 2)
SiteAccessChecker = Callable[[str, str], bool]
RolesLoader = Callable[[str, str], tuple]
SiteCapabilitiesLoader = Callable[[str], Optional[frozenset]]
#: () → tipo de ESTA estación (`workstations.workstation_type`); `""` si no hay registro.
StationTypeLoader = Callable[[], str]


class ApplicationContextService:
    def __init__(
        self,
        *,
        branch_resolver: BranchResolver,
        permissions_loader: PermissionsLoader,
        feature_flags_loader: FeatureFlagsLoader,
        open_operations_checker: Optional[OpenOperationsChecker] = None,
        audit_sink: Optional[AuditSink] = None,
        site_access_checker: Optional[SiteAccessChecker] = None,
        roles_loader: Optional[RolesLoader] = None,
        site_capabilities_loader: Optional[SiteCapabilitiesLoader] = None,
        station_type_loader: Optional[StationTypeLoader] = None,
    ) -> None:
        self._resolve_branch = branch_resolver
        self._load_permissions = permissions_loader
        self._load_feature_flags = feature_flags_loader
        self._has_open_operations = open_operations_checker or (lambda: False)
        self._audit = audit_sink or (lambda event, payload: None)
        self._covers = site_access_checker
        self._load_roles = roles_loader
        self._load_site_capabilities = site_capabilities_loader
        self._load_station_type = station_type_loader

    def change_branch(
        self, context: ApplicationContext, *, new_branch_id: str, now: datetime | None = None,
    ) -> ApplicationContext:
        now = now or datetime.now(timezone.utc)
        self._audit(APPLICATION_CONTEXT_CHANGING, {
            "user_id": context.user_id, "from_branch_id": context.branch_id, "to_branch_id": new_branch_id,
        })

        evaluator = PermissionEvaluator(context)
        if not evaluator.has_permission(PERMISSION_APPLICATION_CONTEXT_SWITCH):
            raise ContextSwitchNotAllowedError(
                "No tiene permiso para cambiar de sucursal (APPLICATION_CONTEXT_SWITCH)."
            )

        if self._has_open_operations():
            raise ContextSwitchNotAllowedError(
                "No se puede cambiar de sucursal: hay operaciones abiertas sin guardar."
            )

        return self._rebuild_at(context, new_branch_id)

    def follow_installation_anchor(
        self, context: ApplicationContext, *, branch_id: str,
    ) -> ApplicationContext:
        """La estación ya se re-ancló: la sesión pasa al sitio anclado (SDLC-SET-001).

        No es un cambio voluntario de sucursal: quien ancla ya fue autorizado por
        el caso de uso, y la sesión opera el sitio de la estación (N01). Por eso no
        exige `APPLICATION_CONTEXT_SWITCH` ni mira operaciones abiertas: el ancla ya
        quedó persistida y seguir en la sucursal anterior es justo el defecto. El
        alcance sí se valida: sin rol en el sitio se rechaza, igual que al iniciar
        sesión, y quien llama debe cerrar la sesión.
        """
        self._audit(APPLICATION_CONTEXT_CHANGING, {
            "user_id": context.user_id, "from_branch_id": context.branch_id, "to_branch_id": branch_id,
        })
        return self._rebuild_at(context, branch_id)

    def switch_session_branch(
        self, context: ApplicationContext, *, branch_id: str,
    ) -> ApplicationContext:
        """«Cambiar sucursal» del shell (SDLC-UI-016): la sesión opera otra sucursal
        y el anclaje de la estación se conserva.

        Decisión del responsable (2026-11-02): lo que autoriza el cambio es que el
        usuario tenga acceso en la sucursal destino (y que vuelva a escribir su
        contraseña, que verifica `SwitchSessionBranchUseCase`), no el permiso plano
        `APPLICATION_CONTEXT_SWITCH`, que no está en el catálogo. Sin verificador de
        alcance se niega (falla cerrado): no se puede saber si el usuario tiene
        acceso allí. Un turno de caja abierto no lo impide.

        Condición de esa aceptación (decisión 2026-12-08, SDLC-ARQ-SCOPE-001): sólo
        en estaciones LOGISTICS, BACK_OFFICE o ADMIN. En POS, con tipo desconocido o
        sin poder leer el tipo de la estación se niega (falla cerrado).
        """
        if not self.session_branch_switch_allowed():
            raise WorkstationSwitchNotAllowedError()
        if self._covers is None:
            raise ContextSwitchNotAllowedError(
                "No se puede verificar su acceso a otras sucursales en esta base.")
        self._audit(APPLICATION_CONTEXT_CHANGING, {
            "user_id": context.user_id, "from_branch_id": context.branch_id, "to_branch_id": branch_id,
        })
        return self._rebuild_at(context, branch_id)

    def session_branch_switch_allowed(self) -> bool:
        """¿Esta estación ofrece «Cambiar sucursal»? Falla cerrado: sin lector del
        tipo de estación, o si la lectura falla, la respuesta es no."""
        from backend.domain.organization.branchless_session import (
            session_branch_switch_allowed,
        )

        if self._load_station_type is None:
            return False
        try:
            tipo = self._load_station_type()
        except Exception:  # noqa: BLE001 - sin tipo legible no se ofrece (falla cerrado)
            return False
        return session_branch_switch_allowed(tipo)

    def _rebuild_at(self, context: ApplicationContext, new_branch_id: str) -> ApplicationContext:
        branch = self._resolve_branch(new_branch_id)
        if branch is None:
            raise BranchNotFoundError(f"La sucursal '{new_branch_id}' no existe o no está activa.")
        # Auditoría enterprise, Fase 2: el permiso de cambiar de sucursal no basta;
        # algún rol del usuario tiene que valer en la sucursal destino.
        if self._covers is not None and not self._covers(context.user_id, branch.id):
            raise ContextSwitchNotAllowedError(
                f"Su usuario no tiene ningún rol en «{branch.name}».")

        new_permissions = self._load_permissions(context.user_id, branch.id)
        new_feature_context = FeatureContext.from_flags_dict(self._load_feature_flags(branch.id))
        new_context = context.with_branch(
            branch_id=branch.id, branch_name=branch.name,
            permissions=frozenset(new_permissions), feature_context=new_feature_context,
            roles=self._load_roles(context.user_id, branch.id) if self._load_roles else None,
            site_capabilities=(self._load_site_capabilities(branch.id)
                               if self._load_site_capabilities else None),
        )

        self._audit(APPLICATION_CONTEXT_CHANGED, {"user_id": context.user_id, "branch_id": new_context.branch_id})
        self._audit(NAVIGATION_CONTEXT_REBUILT, {"user_id": context.user_id, "branch_id": new_context.branch_id})
        return new_context
