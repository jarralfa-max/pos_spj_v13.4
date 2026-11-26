"""SDLC-CORE-002 — los operation_id derivados en rutas de dinero e inventario son UUID.

Antes se armaban concatenando cadenas (`f"{sale_id}:{payment_id}:credit-charge"`,
`f"{op}:dispose"`, `f"{op}:reversal"`…). La REGLA CERO exige UUID y Caja→Finanzas
rechaza lo que no sea UUIDv7, así que el mismo concepto tenía dos estándares.

El estándar es `backend.shared.ids.derived_uuidv7(origen, etiqueta)`: determinista
(un reintento produce el mismo id, la idempotencia se conserva) y con forma UUIDv7
(decisión del responsable 2026-11-02: derivados aceptados según el caso).

Esta guardia busca, en las rutas de dinero e inventario, un `operation_id` (o una
variable `*_op`/`*_operation`) armado con f-string que empiece por otro id seguido
de `:` o `-`.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: Rutas de dinero e inventario (alcance del intent).
_SCOPED = (
    "backend/application/use_cases/finance",
    "backend/application/sales",
    "backend/application/inventory",
    "backend/application/event_handlers/inventory",
    "backend/application/orders_delivery",
    "backend/infrastructure/integrations",
)

_PATTERN = re.compile(
    r"""(operation_id|_op|_operation|operation)\s*=\s*f["']\{[^}]+\}[:\-]""")


def _offenders() -> list[str]:
    found = []
    for rel in _SCOPED:
        for path in sorted((ROOT / rel).rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _PATTERN.search(line):
                    found.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}")
    return found


def test_no_concatenated_operation_ids_in_money_and_inventory_paths():
    offenders = _offenders()
    assert not offenders, (
        "operation_id armado por concatenación; usa derived_uuidv7(origen, etiqueta):\n"
        + "\n".join(offenders))


def test_derived_ids_are_deterministic_uuidv7():
    from backend.shared.ids import derived_uuidv7, is_uuidv7, new_uuid

    padre = new_uuid()
    a = derived_uuidv7(padre, "credit-charge")
    assert is_uuidv7(a)
    assert a == derived_uuidv7(padre, "credit-charge")
    assert a != derived_uuidv7(padre, "credit-charge-void")
