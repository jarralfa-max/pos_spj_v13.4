"""Adaptador ``EmployeeLookupPort`` sobre RRHH (§56, SDLC-ASSET-014).

RRHH es dueño del padrón de empleados; Activos sólo lee una referencia
delgada a través de ``EmployeeQueryService`` (la misma consulta que usa la
pantalla de RRHH). Nunca duplica empleados.
"""

from __future__ import annotations

from backend.domain.assets.exceptions import EmployeeLookupUnavailableError
from backend.domain.assets.integration_ports import EmployeeRef


def _name(row: dict) -> str:
    full = f"{row.get('first_name') or ''} {row.get('last_name') or ''}".strip()
    code = row.get("employee_code") or ""
    return f"{full} ({code})" if code and full else (full or code or str(row.get("id")))


class HrEmployeeLookup:
    def __init__(self, connection, *, query_service=None) -> None:
        if query_service is None:
            from backend.application.queries.hr.hr_query_services import EmployeeQueryService
            query_service = EmployeeQueryService(connection)
        self._employees = query_service

    def find_by_id(self, employee_id: str) -> EmployeeRef | None:
        if not employee_id:
            return None
        try:
            row = self._employees.get_employee(employee_id)
        except Exception as exc:  # sin el esquema de RRHH no se puede afirmar nada
            raise EmployeeLookupUnavailableError(f"RRHH no disponible: {exc}") from exc
        if row is None:
            return None
        return EmployeeRef(id=str(row["id"]), name=_name(row), active=bool(row.get("active")))

    def search(self, query: str, *, limit: int = 20,
               branch_id: str | None = None) -> list[EmployeeRef]:
        try:
            rows = self._employees.list_employees(branch_id=branch_id, active_only=True,
                                                  search=(query or "").strip() or None,
                                                  limit=limit)
        except Exception as exc:
            raise EmployeeLookupUnavailableError(f"RRHH no disponible: {exc}") from exc
        return [EmployeeRef(id=str(r["id"]), name=_name(r), active=bool(r.get("active")))
                for r in rows]
