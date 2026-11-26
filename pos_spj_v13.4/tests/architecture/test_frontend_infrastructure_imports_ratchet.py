"""SDLC-CORE-003 — la UI no crea esquema y no suma importaciones de infraestructura.

Antes RRHH y Proveedores ejecutaban DDL (`create_hr_schema`,
`create_supplier_schema`) cada vez que se construía la vista, y Configuración
instanciaba siete repositorios `Sqlite*` en `configuracion_routes.py`.

1. Ningún archivo de `frontend/` importa `backend.infrastructure.db.schema` ni
   llama a `create_*_schema`: el esquema es de las migraciones.
2. Ratchet: ningún archivo de `frontend/` puede tener MÁS importaciones de
   `backend.infrastructure` que su línea base, ni aparecer uno nuevo. La línea
   base sólo baja: al sacar composición a `backend/infrastructure/desktop`, se
   baja aquí el número en el mismo commit.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_IMPORT = re.compile(r"^\s*(?:from|import)\s+backend\.infrastructure\b", re.M)
_SCHEMA = re.compile(r"backend\.infrastructure\.db\.schema|\bcreate_\w+_schema\s*\(")

#: Importaciones de `backend.infrastructure` por archivo (medidas 2026-11-19).
BASELINE: dict[str, int] = {
    "frontend/desktop/modules/sales_pos/composition.py": 11,
    "frontend/desktop/app.py": 10,
    "frontend/desktop/modules/configuracion/configuracion_routes.py": 3,
    "frontend/desktop/modules/products/composition.py": 5,
    "frontend/desktop/modules/finance/finance_routes.py": 4,
    "frontend/desktop/modules/hr/hr_routes.py": 3,
    "frontend/desktop/ui_self_test.py": 4,
    "frontend/desktop/modules/fidelidad/composition.py": 3,
    "frontend/desktop/modules/inventory/composition.py": 2,
    "frontend/desktop/shell/desktop_shell_window_composition.py": 2,
    "frontend/desktop/modules/cash_register/shell_registration.py": 1,
    "frontend/desktop/modules/customers_crm/composition.py": 1,
    "frontend/desktop/modules/fidelidad/fidelidad_presenter.py": 1,
    "frontend/desktop/modules/fidelidad/pages/instrument_batches_page.py": 1,
    "frontend/desktop/modules/finance/suppliers/supplier_presenter.py": 1,
    "frontend/desktop/modules/logistics/shell_registration.py": 1,
    "frontend/desktop/modules/losses/shell_registration.py": 1,
    "frontend/desktop/modules/meat_processing/shell_registration.py": 1,
    "frontend/desktop/modules/orders_delivery/presenters/new_order_presenter.py": 1,
    "frontend/desktop/modules/purchasing/direct_purchase_routes.py": 1,
    "frontend/desktop/modules/transfers/shell_registration.py": 1,
}


def _frontend_files():
    return sorted((ROOT / "frontend").rglob("*.py"))


def test_frontend_never_creates_schema():
    offenders = []
    for path in _frontend_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _SCHEMA.search(line):
                offenders.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}")
    assert not offenders, "DDL desde la UI (va en migrations/):\n" + "\n".join(offenders)


def test_frontend_infrastructure_imports_do_not_grow():
    grown = []
    for path in _frontend_files():
        rel = path.relative_to(ROOT).as_posix()
        count = len(_IMPORT.findall(path.read_text(encoding="utf-8")))
        if count > BASELINE.get(rel, 0):
            grown.append(f"{rel}: {count} > {BASELINE.get(rel, 0)}")
    assert not grown, (
        "Más importaciones de backend.infrastructure en la UI; compón en "
        "backend/infrastructure/desktop:\n" + "\n".join(grown))
