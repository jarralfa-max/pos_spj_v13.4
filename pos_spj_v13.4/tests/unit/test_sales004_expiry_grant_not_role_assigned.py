"""SDLC-SALES-004 — decisión del responsable del 2026-12-08 (2): la concesión
nueva y acotada de Inventario (`SALES_SUSPENSION_EXPIRY_GRANT`) NO se asigna
automáticamente a ningún rol.

No está en el catálogo de permisos otorgables, ni en migraciones, ni en
semillas de esquema, ni en las listas de administrador / dueño
(`system_owner`). El proceso de fondo (barrido de 8 h y cierre de caja) queda
autorizado por la concesión que Inventario —el dueño— declara en código para
ESE módulo origen, en nombre de quien suspendió la venta y sin consultar roles.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.application.inventory.integration_grants import (
    GRANTS,
    SALES_SUSPENSION_EXPIRY_GRANT,
    inventory_integration_policy,
    inventory_policy_for,
)
from backend.application.inventory.permissions import InventoryPermissions as P
from backend.application.sales.use_cases.suspension_sweep_use_cases import (
    EXPIRY_SOURCE_MODULE,
)
from backend.shared.ids import new_uuid

_ROOT = Path(__file__).resolve().parents[2]


def test_la_concesion_de_expiracion_solo_libera_y_solo_para_quien_suspendio():
    assert GRANTS[EXPIRY_SOURCE_MODULE] is SALES_SUSPENSION_EXPIRY_GRANT
    assert SALES_SUSPENSION_EXPIRY_GRANT.owner_context == "inventory"
    assert SALES_SUSPENSION_EXPIRY_GRANT.permissions == frozenset({P.RESERVATION_RELEASE})

    suspendio, otro = new_uuid(), new_uuid()
    # Se construye SIN conexión: la decisión no consulta roles ni rol_permisos.
    _policy, checker = inventory_policy_for(EXPIRY_SOURCE_MODULE, suspendio)
    assert checker.has_permission(suspendio, P.RESERVATION_RELEASE) is True
    assert checker.has_permission(suspendio, P.RESERVATION_CREATE) is False
    assert checker.has_permission(suspendio, P.MOVEMENT_CREATE) is False
    assert checker.has_permission(otro, P.RESERVATION_RELEASE) is False
    # Sin operador no concede nada (nunca un usuario «sistema»).
    sin_operador = inventory_integration_policy(EXPIRY_SOURCE_MODULE, "")
    with pytest.raises(Exception):
        sin_operador.require("", P.RESERVATION_RELEASE)


def _sources_that_could_assign_roles() -> list[Path]:
    """Todo lo que siembra o concede permisos a roles: migraciones (las tres
    carpetas), esquemas con semillas, el catálogo otorgable y las listas de
    administrador / dueño (`system_owner`)."""
    archivos: list[Path] = []
    for carpeta in ("migrations", "backend/infrastructure/db/migrations",
                    "backend/infrastructure/db/schema"):
        archivos.extend((_ROOT / carpeta).rglob("*.py"))
    archivos.extend(_ROOT / f for f in (
        "backend/application/security/permission_catalog.py",
        "backend/security/permissions/principals.py",
        "backend/bootstrap/application_context.py",
    ))
    return [f for f in archivos if "__pycache__" not in f.parts]


def test_la_concesion_de_expiracion_no_se_siembra_ni_se_cataloga():
    fuentes = _sources_that_could_assign_roles()
    assert len(fuentes) > 300            # las migraciones sí se recorrieron
    marcas = (EXPIRY_SOURCE_MODULE, "SALES_SUSPENSION_EXPIRY")
    culpables = [
        str(f.relative_to(_ROOT)) for f in fuentes
        if any(m in f.read_text(encoding="utf-8", errors="replace") for m in marcas)]
    assert culpables == [], f"la concesión de expiración se asigna en: {culpables}"

    from backend.application.security.permission_catalog import catalog_entries
    codigos = [d.code.lower() for d in catalog_entries()]
    assert codigos, "catálogo vacío: la prueba no estaría midiendo nada"
    assert not [c for c in codigos if "suspension_expiry" in c or "suspension.expir" in c]


def test_la_concesion_vive_solo_en_inventario_y_en_la_expiracion():
    """Los únicos archivos de código que la nombran son quien la declara
    (Inventario, dueño) y quien la usa (la expiración)."""
    esperados = {
        "backend/application/inventory/integration_grants.py",
        "backend/application/sales/use_cases/suspension_sweep_use_cases.py",
    }
    candidatos = [
        *(_ROOT / "backend/application/inventory").rglob("*.py"),
        *(_ROOT / "backend/application/sales").rglob("*.py"),
        *(_ROOT / "backend/application/security").rglob("*.py"),
        *(_ROOT / "backend/security").rglob("*.py"),
        *(_ROOT / "backend/bootstrap").rglob("*.py"),
    ]
    nombran = {
        f.relative_to(_ROOT).as_posix() for f in candidatos
        if "__pycache__" not in f.parts
        and ("SALES_SUSPENSION_EXPIRY" in f.read_text(encoding="utf-8", errors="replace")
             or f'"{EXPIRY_SOURCE_MODULE}"' in f.read_text(encoding="utf-8", errors="replace"))
    }
    assert nombran == esperados
