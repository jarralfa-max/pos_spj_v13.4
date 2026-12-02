"""ApplicationContextBuilder — SHELL-7.

Convierte un login correcto (`AuthenticateUserUseCase`) en un
`ApplicationContext` real (SHELL-6): quién es, desde dónde, con qué permisos y
con qué capacidades encendidas.

El bootstrap no habla SQL (§12). Cada dato lo pide a la pieza que ya es dueña
de esa pregunta:

    permisos      -> PermissionQueryService  (backend/application/security/)
    capacidades   -> BranchFeatureFlagsQuery (backend/application/feature_flags/)
    instalación   -> SqliteInstallationRepository
    sucursal      -> SqliteBranchDirectoryRepository

Los repositorios se construyen aquí, en el momento de armar el contexto, y no
en `__init__`: `build()` es la composición de un contexto de sesión, y crear
adaptadores antes de que haya sesión sólo los dejaría esperando.

SITIO DE LA SESIÓN (auditoría enterprise, Fase 2; N01) — la sesión opera el sitio
anclado a ESTA estación (`sucursal_instalacion_id`), no la sucursal propia del
usuario: antes un cajero de otra sucursal que entraba en esta caja vendía el
inventario de la suya. Sin ancla no hay sesión operativa (SDLC-ARQ-TERM-002):
sólo entra quien puede re-anclar, sin sucursal ni módulos operativos. El usuario
necesita un rol cuyo ámbito cubra el sitio (`AccessScopeResolver`); si no, el
inicio de sesión se rechaza (`SiteAccessDeniedError`). Los permisos y los roles
son los que valen EN ese sitio, el alcance (`assigned_branch_ids`) son todos los
sitios que cubren sus roles (toda la empresa si alguno es de toda la empresa) y
`site_capabilities` son las capacidades de la unidad (POS, CAJA, …).
"""
from __future__ import annotations

from backend.application.feature_flags.branch_feature_flags_query import (
    BranchFeatureFlagsQuery,
)
from backend.application.security.access_scope import AccessScopeResolver
from backend.application.security.permission_query_service import PermissionQueryService
from backend.application.configuracion.permissions import ConfiguracionPermissions
from backend.bootstrap.application_context_errors import (
    SiteAccessDeniedError,
    StationNotAnchoredError,
)
from backend.bootstrap.permission_evaluator import PermissionEvaluator
from backend.bootstrap.terminal_identity import register_terminal
from backend.application.software_updates.installation import enabled_capabilities_for
from backend.bootstrap.application_context import (
    ApplicationContext,
    FeatureContext,
    default_workstation_id,
)
from backend.bootstrap.application_context_service import (
    ApplicationContextService,
    BranchLookupResult,
)
from backend.infrastructure.db.repositories.feature_flags.feature_flag_repository import (
    SqliteFeatureFlagRepository,
)
from backend.infrastructure.db.repositories.feature_flags.feature_flag_rule_repository import (
    SqliteFeatureFlagRuleRepository,
)
from backend.infrastructure.db.repositories.organization.org_unit_repository import (
    SqliteOrgUnitRepository,
)
from backend.infrastructure.db.repositories.security.permission_repository import (
    SqlitePermissionRepository,
)
from backend.infrastructure.db.repositories.settings.branch_directory_repository import (
    SqliteBranchDirectoryRepository,
)
from backend.infrastructure.db.repositories.settings.installation_branch_repository import (
    SqliteInstallationBranchRepository,
)
from backend.security.authentication.authenticate_user_use_case import AuthenticationResult
from backend.security.provisioning.installation_repository import SqliteInstallationRepository
from backend.shared.app_paths import AppPaths


class ApplicationContextBuilder:
    def __init__(self, conn) -> None:
        self._conn = conn

    def build(
        self, auth_result: AuthenticationResult, *, workstation_type: str = "",
        branchless: bool = False,
    ) -> ApplicationContext:
        credentials = auth_result.credentials
        session = auth_result.session

        installation = SqliteInstallationRepository(self._conn).get()
        branches = SqliteBranchDirectoryRepository(self._conn)
        permission_repo = SqlitePermissionRepository(self._conn)
        resolver = AccessScopeResolver(permission_repo)

        site_id, site_name = self._session_site()
        anchor_id = site_id   # el anclaje de la estación no cambia (SDLC-ARQ-TERM-002)
        # SDLC-ARQ-SCOPE-001: sin sucursal sólo un perfil transversal y sólo en
        # estaciones LOGISTICS, BACK_OFFICE o ADMIN; se abre si la pide, si la
        # estación no tiene ancla o si su alcance no cubre el sitio anclado.
        station_type = workstation_type or self._station_type()
        sin_sucursal = False
        if branchless or not site_id or (
                resolver.supports_scopes and not resolver.covers(credentials.id, site_id)):
            sin_sucursal = self._branchless_allowed(resolver, credentials.id, station_type)
            if branchless and not sin_sucursal:
                raise SiteAccessDeniedError("una sesión sin sucursal en esta estación")
        if sin_sucursal:
            site_id, site_name = "", ""
        elif site_id and resolver.supports_scopes and not resolver.covers(credentials.id,
                                                                            site_id):
            raise SiteAccessDeniedError(site_name or site_id)

        query = PermissionQueryService(permission_repo)
        permissions = query.permission_codes_for_user(credentials.id, site_id)
        roles = query.roles_for(credentials.id, site_id) or (credentials.role,)

        flags = BranchFeatureFlagsQuery(
            SqliteFeatureFlagRepository(self._conn),
            SqliteFeatureFlagRuleRepository(self._conn),
        ).flags_for(site_id, user_id=credentials.id)

        # Alcance: todos los sitios que cubren sus roles. Antes eran sólo las
        # filas de `usuarios_sucursales`; ahora también la herencia por jerarquía
        # (un rol en una región alcanza sus sucursales) y los roles de toda la
        # empresa (todas las sucursales activas).
        if resolver.supports_scopes:
            reach = resolver.reach(credentials.id)
            assigned = (permission_repo.active_site_ids() if reach.company_wide
                        else reach.site_ids)
        else:
            assigned = frozenset(branches.assigned_branch_ids(credentials.id))

        terminal_id = register_terminal(self._conn, branch_id=anchor_id,
                                        workstation_type=workstation_type)
        context = ApplicationContext(
            installation_id=installation.id if installation else "",
            company_id=(installation.company_id or "") if installation else "",
            branch_id=site_id,
            branch_name=site_name,
            assigned_branch_ids=frozenset(assigned),
            # Sin ancla, ningún módulo que exija capacidad del sitio (Ventas, Caja,
            # Inventario, Compras, Finanzas…) se ofrece ni se concede: sesión de
            # reparación (SDLC-ARQ-TERM-002).
            site_capabilities=(self._site_capabilities(site_id) if site_id
                               else None if sin_sucursal else frozenset()),
            branchless=sin_sucursal,
            # Id persistente de la terminal, no el hostname (SDLC-ARQ-TERM-001).
            # `default_workstation_id()` sólo queda para bases sin el registro.
            workstation_id=(session.workstation_id or terminal_id
                            or default_workstation_id()),
            workstation_type=workstation_type,
            user_id=credentials.id,
            user_name=credentials.full_name or credentials.username,
            roles=tuple(roles),
            permissions=frozenset(permissions),
            feature_context=FeatureContext.from_flags_dict(flags),
            session_id=session.session_id,
            capabilities=enabled_capabilities_for(AppPaths.from_environment()),
        )
        if not site_id and not sin_sucursal and not PermissionEvaluator(context).has_permission(
                ConfiguracionPermissions.ESTACION_REANCLAR):
            raise StationNotAnchoredError()
        return context

    @staticmethod
    def _branchless_allowed(resolver, user_id: str, station_type: str) -> bool:
        """Transversal = alcance de toda la empresa o de más de un sitio."""
        from backend.domain.organization.branchless_session import branchless_session_allowed

        if not resolver.supports_scopes:
            return False
        alcance = resolver.reach(user_id)
        transversal = alcance.company_wide or len(alcance.site_ids) > 1
        return branchless_session_allowed(station_type, transversal=transversal)

    def _station_type(self) -> str:
        """Tipo de ESTA estación (Configuración → Estaciones); `""` si no hay registro."""
        from backend.bootstrap.terminal_identity import current_terminal_id
        from backend.infrastructure.db.repositories.settings.terminal_identity_repository import (
            SqliteTerminalIdentityRepository,
        )

        terminal = current_terminal_id(self._conn)
        if not terminal:
            return ""
        return SqliteTerminalIdentityRepository(self._conn).workstation_type(terminal)

    def _session_site(self) -> tuple[str, str]:
        """El sitio anclado a esta estación, o `("", "")` si no tiene ancla.

        SDLC-ARQ-TERM-002: sin ancla ya NO se usa la sucursal propia del usuario
        —eso cambiaba la sucursal de la estación en silencio al iniciar sesión—.
        Sólo quien puede re-anclar entra, a una sesión sin sucursal ni módulos
        operativos, para anclarla; los demás reciben `StationNotAnchoredError`.
        """
        ancla = SqliteInstallationBranchRepository(self._conn).get()
        if ancla:
            return str(ancla[0]), str(ancla[1] or "")
        return "", ""

    def _site_capabilities(self, site_id: str) -> frozenset[str] | None:
        """Capacidades de la unidad del sitio. `None` (no restringe) si la base no
        tiene estructura organizacional o el sitio no tiene unidad."""
        return SqliteOrgUnitRepository(self._conn).site_capabilities(site_id)

    def context_service(self, *, user_id: str) -> ApplicationContextService:
        """El servicio de cambio de contexto con los MISMOS puertos que `build()`,
        para que un contexto reconstruido en sesión valga lo mismo que uno de login
        (SDLC-SET-001)."""
        branches = SqliteBranchDirectoryRepository(self._conn)
        permission_repo = SqlitePermissionRepository(self._conn)
        resolver = AccessScopeResolver(permission_repo)
        query = PermissionQueryService(permission_repo)
        flags = BranchFeatureFlagsQuery(
            SqliteFeatureFlagRepository(self._conn),
            SqliteFeatureFlagRuleRepository(self._conn),
        )

        def resolve_branch(branch_id: str) -> BranchLookupResult | None:
            rows = branches.search(branch_ids=(branch_id,), active_only=True, limit=1)
            if not rows:
                return None
            return BranchLookupResult(id=str(rows[0]["id"]), name=str(rows[0]["nombre"] or ""))

        return ApplicationContextService(
            branch_resolver=resolve_branch,
            permissions_loader=query.permission_codes_for_user,
            feature_flags_loader=lambda branch_id: flags.flags_for(branch_id, user_id=user_id),
            site_access_checker=resolver.covers if resolver.supports_scopes else None,
            roles_loader=query.roles_for,
            site_capabilities_loader=self._site_capabilities,
        )
