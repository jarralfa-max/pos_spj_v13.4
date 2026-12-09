"""Presenter bridge between the Activos desktop UI and backend services (ASSET-16+).

Mirrors ``frontend/desktop/modules/customers_crm/customers_crm_presenter.py``'s
thin-bridge shape: pages never touch a repository, a QueryService import, or
raw SQL themselves, and this presenter never receives the whole app's
dependency container wholesale (enforced by the ASSET-1 UI guardrails).
Query services are looked up by name from a dict injected at construction —
ASSET-16 only builds the routing/navigation shell, so that dict is normally
empty until a composition root (not built this session, see
``docs/refactor/ASSET-15_integraciones.md``'s "Siguiente fase") wires real
``AssetDirectoryQueryService``/``AssetDashboardQueryService``/etc. instances
in. Every read method degrades to an empty/zeroed result rather than raising
when unwired — a page must always have something safe to render.

ASSET-17 adds ``dashboard()``. ASSET-18 adds ``directory()``/``detail()``.
ASSET-19 adds ``work_orders()``. Writes go through ``run_command()``
(SDLC-ASSET-011+), which calls the use cases in
``backend/application/assets/use_cases/`` with a fresh ``operation_id``:
custody/loans (014), transfers (015), work orders and plans (016), meters
(017). SDLC-ASSET-018 adds ``maintenance_board()``/``maintenance_agenda()``
and the work-order form options; the board's moves call those use cases.
"""

from __future__ import annotations

from backend.application.assets.permissions import AssetPermissions
from backend.application.assets.result import AssetResult
from backend.application.assets.scopes import NO_ASSET_SCOPE, AssetDataScope
from backend.application.assets.use_cases.base import AssetCommandContext
from backend.application.assets.queries.dto import (
    AssetDashboardKPIsDTO,
    AssetDetailDTO,
    AssetSummaryDTO,
    MaintenanceWorkOrderSummaryDTO,
)
from backend.shared.ids import new_uuid
from frontend.desktop.modules.assets.capability_resolver import resolve_assets_capabilities
from frontend.desktop.modules.assets.view_models import AssetsCapabilities

#: Valor del filtro de sucursal del directorio que lista todas las del alcance.
ALL_BRANCHES = "*"


class AssetsPresenter:
    def __init__(self, *, session_context, query_services: dict[str, object] | None = None,
                 scope_resolver=None, commands=None) -> None:
        self._session = session_context
        self._query_services = dict(query_services or {})
        # SDLC-ASSET-011/014: fachada de casos de uso (escritura). Sin ella, toda
        # acción falla con un mensaje; nada cambia sólo en la pantalla.
        self._commands = commands
        # SDLC-ASSET-007: alcance de datos por permiso. Sin resolvedor, alcance
        # vacío: ningún servicio devuelve filas (fallo cerrado).
        self._scope_resolver = scope_resolver

    def scope(self, permission: str) -> AssetDataScope:
        if self._scope_resolver is None:
            return NO_ASSET_SCOPE
        return self._scope_resolver.resolve(self.current_user_id(), permission)

    def can(self, permission: str) -> bool:
        checker = getattr(self._session, "tiene_permiso", None)
        return bool(callable(checker) and checker(permission))

    def capabilities(self) -> AssetsCapabilities:
        return resolve_assets_capabilities(self.can)

    def query_service(self, key: str) -> object | None:
        return self._query_services.get(key)

    def current_user_id(self) -> str:
        return str(getattr(self._session, "user_id", "") or "")

    def current_branch_id(self) -> str:
        return str(getattr(self._session, "sucursal_id", "") or "")

    def dashboard(self, *, branch_id: str | None = None) -> AssetDashboardKPIsDTO:
        service = self.query_service("dashboard")
        if service is None:
            return AssetDashboardKPIsDTO(
                total_assets=0, available=0, in_maintenance=0,
                out_of_service=0, disposal_pending=0)
        return service.kpis(branch_id=branch_id or self.current_branch_id() or None,
                            scope=self.scope(AssetPermissions.DASHBOARD_VIEW))

    def _directory_rows(self, branch_id: str | None) -> list[AssetSummaryDTO]:
        service = self.query_service("directory")
        if service is None:
            return []
        scope = self.scope(AssetPermissions.VIEW)
        target = self.current_branch_id() if branch_id is None else branch_id
        if target and target != ALL_BRANCHES:
            return service.list_by_branch(target, scope=scope)
        return service.list_all(scope=scope)

    def directory(self, *, branch_id: str | None = None, search: str = "",
                  status: str | None = None, condition: str | None = None,
                  criticality: str | None = None, category_id: str | None = None,
                  location_id: str | None = None, custodian_user_id: str | None = None,
                  warranty_status: str | None = None) -> list[AssetSummaryDTO]:
        """Directorio de §93. ``branch_id`` None = sucursal de la sesión;
        ``ALL_BRANCHES`` = todas las del alcance."""
        return self._filtered(
            self._directory_rows(branch_id), search=search, status=status,
            condition=condition, criticality=criticality, category_id=category_id,
            location_id=location_id, custodian_user_id=custodian_user_id,
            warranty_status=warranty_status)

    def directory_options(self) -> dict[str, list[tuple[str, str]]]:
        """Opciones de los filtros de catálogo (categoría, sucursal, ubicación,
        custodio) a partir de los activos que el usuario alcanza."""
        rows = self._directory_rows(ALL_BRANCHES)

        def _pairs(id_attr: str, name_attr: str) -> list[tuple[str, str]]:
            found: dict[str, str] = {}
            for row in rows:
                key = getattr(row, id_attr, None)
                if key and key not in found:
                    found[key] = getattr(row, name_attr, None) or "—"
            return sorted(found.items(), key=lambda pair: pair[1].lower())

        return {
            "categories": _pairs("category_id", "category_name"),
            "branches": _pairs("branch_id", "branch_name"),
            "locations": _pairs("location_id", "location_name"),
            "custodians": _pairs("custodian_user_id", "custodian_name"),
        }

    def detail(self, asset_id: str) -> AssetDetailDTO | None:
        service = self.query_service("detail")
        if service is None:
            return None
        return service.get(asset_id, scope=self.scope(AssetPermissions.VIEW))

    def work_orders(self, *, branch_id: str | None = None) -> list[MaintenanceWorkOrderSummaryDTO]:
        service = self.query_service("work_orders")
        if service is None:
            return []
        return service.list_all_open(branch_id=branch_id or self.current_branch_id() or None,
                                     scope=self.scope(AssetPermissions.WORK_ORDER_VIEW))

    # ── escritura (SDLC-ASSET-011+) ─────────────────────────────────────────
    def run_command(self, name: str, *args, reason: str = "", authorized_by: str | None = None,
                    **kwargs) -> AssetResult:
        """Ejecuta un caso de uso con un ``operation_id`` nuevo por acción del usuario."""
        if self._commands is None:
            return AssetResult.fail("Las acciones de Activos no están disponibles", "UNAVAILABLE")
        context = AssetCommandContext(
            user_id=self.current_user_id(), operation_id=new_uuid(),
            branch_id=self.current_branch_id() or None,
            workstation_id=str(getattr(self._session, "terminal_id", "")
                               or getattr(self._session, "workstation_id", "") or "") or None,
            reason=reason, authorized_by=authorized_by)
        try:
            return self._commands.use_case(name).execute(context, *args, **kwargs)
        except Exception as exc:  # la pantalla siempre recibe un resultado
            return AssetResult.fail(str(exc), "INVALID")

    # ── custodia y préstamos (SDLC-ASSET-014) ────────────────────────────────
    def custody_rows(self) -> list:
        service = self.query_service("custody")
        if service is None:
            return []
        return service.active_custody(scope=self.scope(AssetPermissions.CUSTODY_VIEW))

    def loan_rows(self) -> list:
        service = self.query_service("custody")
        if service is None:
            return []
        return service.active_loans(scope=self.scope(AssetPermissions.CUSTODY_VIEW))

    def custody_history(self, asset_id: str) -> list:
        service = self.query_service("custody")
        if service is None:
            return []
        return service.history(asset_id, scope=self.scope(AssetPermissions.CUSTODY_HISTORY_VIEW))

    def available_assets(self) -> list[tuple[str, str]]:
        service = self.query_service("custody")
        if service is None:
            return []
        return service.available_assets(scope=self.scope(AssetPermissions.ASSIGN))

    def search_employees(self, text: str) -> list[tuple[str, str]]:
        service = self.query_service("custody")
        if service is None:
            return []
        try:
            return service.search_employees(text, branch_id=self.current_branch_id() or None)
        except Exception:
            return []

    # ── transferencias (SDLC-ASSET-015) ───────────────────────────────────────
    def transfer_rows(self) -> list:
        service = self.query_service("transfers")
        if service is None:
            return []
        return service.list_recent(scope=self.scope(AssetPermissions.TRANSFER_VIEW))

    def transferable_assets(self) -> list[tuple[str, str]]:
        service = self.query_service("transfers")
        if service is None:
            return []
        return service.transferable_assets(scope=self.scope(AssetPermissions.TRANSFER_REQUEST))

    def transfer_destinations(self) -> list[tuple[str, str]]:
        service = self.query_service("transfers")
        if service is None:
            return []
        current = self.current_branch_id()
        return [(b, n) for b, n in service.destination_branches(
            scope=self.scope(AssetPermissions.TRANSFER_REQUEST)) if b != current]

    # ── mantenimiento (SDLC-ASSET-018) ───────────────────────────────────────
    def maintenance_board(self) -> list:
        service = self.query_service("maintenance")
        if service is None:
            return []
        return service.board(scope=self.scope(AssetPermissions.WORK_ORDER_VIEW),
                             branch_id=self.current_branch_id() or None)

    def maintenance_agenda(self, view: str, anchor) -> list:
        service = self.query_service("maintenance")
        if service is None:
            return []
        return service.agenda(scope=self.scope(AssetPermissions.WORK_ORDER_VIEW), view=view,
                              anchor=anchor)

    def work_order_assets(self) -> list[tuple[str, str]]:
        service = self.query_service("maintenance")
        if service is None:
            return []
        return service.work_order_assets(scope=self.scope(AssetPermissions.WORK_ORDER_CREATE))

    def maintenance_technicians(self, text: str = "") -> list[tuple[str, str]]:
        service = self.query_service("maintenance")
        if service is None:
            return []
        try:
            return service.technicians(text, branch_id=self.current_branch_id() or None)
        except Exception:
            return []

    def maintenance_suppliers(self, text: str = "") -> list[tuple[str, str]]:
        service = self.query_service("maintenance")
        if service is None:
            return []
        try:
            return service.suppliers(text)
        except Exception:
            return []

    def asset_meters(self) -> list[tuple[str, str]]:
        service = self.query_service("maintenance")
        if service is None:
            return []
        return service.meters(scope=self.scope(AssetPermissions.WORK_ORDER_START))

    def work_order_pending_tasks(self, work_order_id: str) -> list[tuple[str, str]]:
        service = self.query_service("maintenance")
        if service is None:
            return []
        return service.pending_tasks(work_order_id)

    @staticmethod
    def _filtered(items: list[AssetSummaryDTO], *, search: str, status: str | None = None,
                  condition: str | None = None, criticality: str | None = None,
                  category_id: str | None = None, location_id: str | None = None,
                  custodian_user_id: str | None = None,
                  warranty_status: str | None = None) -> list[AssetSummaryDTO]:
        def _value(member) -> str | None:
            return getattr(member, "value", member)

        result = items
        for attr, wanted, as_enum in (
            ("status", status, True), ("condition", condition, True),
            ("criticality", criticality, True), ("warranty_status", warranty_status, True),
            ("category_id", category_id, False), ("location_id", location_id, False),
            ("custodian_user_id", custodian_user_id, False),
        ):
            if wanted:
                result = [i for i in result
                          if (_value(getattr(i, attr, None)) if as_enum
                              else getattr(i, attr, None)) == wanted]
        needle = search.strip().lower()
        if needle:
            result = [
                i for i in result
                if any(needle in (text or "").lower() for text in (
                    i.name, i.asset_number, getattr(i, "serial_number", None),
                    getattr(i, "tag_number", None)))
            ]
        return result
