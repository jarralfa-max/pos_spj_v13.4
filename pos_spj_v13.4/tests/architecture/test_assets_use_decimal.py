"""ASSET-1 (§8, §64, §99, §110) — Activos is Decimal-only, never float, for
any monetary/cost amount. AST-based so docstrings/comments that merely
mention "float" (e.g. `isinstance(x, float)` guards) never trigger.

SDLC-ASSET-002: el escaneo de backend incluye el andamiaje huérfano de fuera
de las raíces EAM. Sus ``float`` conocidos quedan en una lista de baja visible
(se borran con SDLC-ASSET-003); uno nuevo falla. Sin esquema, la prueba de
columnas REAL se omite a la vista en lugar de pasar en verde.
"""

from __future__ import annotations

import ast
import re
from collections import Counter

import pytest

from tests.architecture.assets_guardrails import (
    ASSET_SCHEMA_FILE,
    PENDING_ASSET_ROOTS,
    asset_backend_py_files,
    relative,
)

_REAL_COLUMN = re.compile(r"^\s*\w+\s+REAL\b", re.IGNORECASE)

# Lista de baja: float que ya existía en andamiaje muerto (SDLC-ASSET-003 lo
# borra). Sólo puede bajar: si el archivo tiene más, falla; si tiene menos,
# también falla para que la lista se ajuste.
SCAFFOLDING_FLOAT_BURN_DOWN = {
    "backend/application/commands/asset_commands.py": 2,
}


def _is_float_name(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "float"


def _float_offenders() -> list[tuple[str, str]]:
    offenders = []
    for path in asset_backend_py_files():
        rel = relative(path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_float_name(node.func):
                offenders.append((rel, f"{rel}:{node.lineno}: float() call"))
            if isinstance(node, ast.AnnAssign) and node.annotation is not None \
                    and _is_float_name(node.annotation):
                offenders.append((rel, f"{rel}:{node.lineno}: float annotation"))
            if isinstance(node, ast.arg) and node.annotation is not None \
                    and _is_float_name(node.annotation):
                offenders.append((rel, f"{rel}:{node.lineno}: float arg"))
            if isinstance(node, ast.FunctionDef) and node.returns is not None \
                    and _is_float_name(node.returns):
                offenders.append((rel, f"{rel}:{node.lineno}: -> float"))
    return offenders


def test_assets_code_has_no_float_usage():
    offenders = [msg for rel, msg in _float_offenders() if rel not in SCAFFOLDING_FLOAT_BURN_DOWN]
    assert not offenders, "uso de float en Activos (usar Decimal/Money):\n" + "\n".join(offenders)


def test_scaffolding_float_burn_down_only_shrinks():
    counts = Counter(rel for rel, _ in _float_offenders() if rel in SCAFFOLDING_FLOAT_BURN_DOWN)
    drift = {rel: (counts.get(rel, 0), allowed)
             for rel, allowed in SCAFFOLDING_FLOAT_BURN_DOWN.items()
             if counts.get(rel, 0) != allowed}
    assert not drift, (
        "La lista de baja de float del andamiaje no coincide (encontrados, permitidos); "
        f"ajústala hacia abajo o quita el float nuevo: {drift}")


def test_assets_schema_has_no_real_columns():
    if not ASSET_SCHEMA_FILE.exists():
        pytest.skip(
            "assets_schema.py aún no existe; lo crea "
            f"{PENDING_ASSET_ROOTS.get(ASSET_SCHEMA_FILE, 'la fase de persistencia')}")
    offenders = [
        line.strip() for line in ASSET_SCHEMA_FILE.read_text(encoding="utf-8").splitlines()
        if _REAL_COLUMN.search(line)
    ]
    assert not offenders, "columnas REAL en assets_schema (usar TEXT/Decimal):\n" + "\n".join(offenders)
