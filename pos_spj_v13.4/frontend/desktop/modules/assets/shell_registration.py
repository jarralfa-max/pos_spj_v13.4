"""Registro de Activos en el shell canónico.

Hasta ahora el módulo estaba construido —12 archivos, presentador, espacio de
trabajo y páginas— y **no se podía abrir**: no tenía este archivo, que es lo que
el shell importa para saber que un módulo existe. Una pantalla completa sin
entrada de menú no falla nunca; simplemente no existe para el usuario.

SDLC-ASSET-012: la composición inyecta los servicios de consulta del registro
(tablero, directorio y detalle) sobre los repositorios SQLite de SDLC-ASSET-010
(`build_asset_query_services`). Mantenimiento, custodia, garantías y bajas aún
no tienen persistencia: sus lecturas siguen degradando a vacío en
`AssetsPresenter`. Todavía no hay alta ni edición (SDLC-ASSET-011/013).
"""
from __future__ import annotations

from typing import Optional

from backend.security.permissions.codes import module_view_permission
from frontend.desktop.shell.modules.module_descriptor import ModuleDescriptor
from frontend.desktop.shell.modules.startup_mode import StartupMode
from frontend.desktop.shell.routing.route_definition import RouteDefinition

ASSETS_MODULE_ID = "assets"
ASSETS_ROUTE_ID = "assets.workspace"
ASSETS_VIEW_FACTORY_ID = "assets.workspace_view"

#: `ACTIVOS.ver`, que YA existe en `CANONICAL_MODULE_PERMISSIONS` — no un
#: permiso inventado para esta migración. Importa que sea punteado: un código
#: plano no tiene módulo, así que no se puede cotejar contra el catálogo ni
#: otorgar desde la matriz de Configuración, y la entrada quedaría invisible
#: para todos salvo el administrador, que lleva el comodín global y por eso no
#: lo notaría.
ASSETS_REQUIRED_PERMISSION = module_view_permission("ACTIVOS")


def build_assets_module_descriptor() -> ModuleDescriptor:
    return ModuleDescriptor(
        module_id=ASSETS_MODULE_ID,
        display_name="Activos",
        startup_mode=StartupMode.LAZY,
        routes=(ASSETS_ROUTE_ID,),
        permissions=frozenset({ASSETS_REQUIRED_PERMISSION}),
    )


def build_assets_route_definition() -> RouteDefinition:
    return RouteDefinition(
        route_id=ASSETS_ROUTE_ID,
        module_id=ASSETS_MODULE_ID,
        title="Activos",
        view_factory_id=ASSETS_VIEW_FACTORY_ID,
        breadcrumb=("Activos",),
        required_permission=ASSETS_REQUIRED_PERMISSION,
    )


def create_assets_view(connection, session_context):
    """Raíz de composición del módulo.

    `connection` construye el resolvedor de alcance (SDLC-ASSET-007) y los
    servicios de consulta (SDLC-ASSET-012).
    """
    from backend.application.assets.queries.composition import build_asset_query_services
    from backend.application.assets.scope_resolver import AssetScopeResolver
    from backend.application.assets.use_cases.composition import build_asset_command_service
    from frontend.desktop.modules.assets.assets_presenter import AssetsPresenter
    from frontend.desktop.modules.assets.assets_workspace import AssetsWorkspace

    presenter = AssetsPresenter(
        session_context=session_context,
        query_services=build_asset_query_services(connection),
        # SDLC-ASSET-007: el alcance sale del resolvedor común de sucursales.
        scope_resolver=AssetScopeResolver.from_connection(connection),
        # SDLC-ASSET-011/014: los casos de uso, con el verificador de la sesión.
        commands=build_asset_command_service(connection, session_context),
    )
    return AssetsWorkspace(presenter)


class AssetsModuleActivator:
    """`ModuleActivator` estructural, la misma convención que el resto.

    Registra la fábrica de vista real contra el registro vivo, con los dos
    únicos valores que `create_assets_view` necesita — nunca el paquete entero
    de dependencias de la aplicación, que es lo que las guardias de ASSET-1
    prohíben que llegue a la UI.
    """

    def __init__(
        self, *, connection, view_factory_registry, session_context: Optional[object] = None,
    ) -> None:
        self._connection = connection
        self._session_context = session_context
        self._view_factories = view_factory_registry

    def activate(self, module: ModuleDescriptor) -> None:
        self._view_factories.register(
            ASSETS_VIEW_FACTORY_ID,
            lambda: create_assets_view(self._connection, self._session_context),
        )
