"""SDLC-ASSET-002 — las guardias de Activos no pueden pasar en vacío.

Las guardias de §110 escanean raíces fijas. Si una raíz está mal escrita o
todavía no existe, la guardia pasa sin revisar nada. Aquí se exige que:

- cada raíz canónica exista o esté declarada a la vista como pendiente, con
  el ítem que la crea; una raíz pendiente que ya existe falla, para que la
  declaración se quite y las guardias empiecen a morder;
- la lista de andamiaje huérfano apunte a archivos reales (relativos a
  ``pos_spj_v13.4/``) y los escaneos de las guardias la incluyan;
- ningún código fuera de ``migrations/`` lea ni escriba las tablas legacy de
  activos (SDLC-ASSET-004 deja de crearlas).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from tests.architecture.assets_guardrails import (
    ALL_ASSET_CODE_ROOTS,
    ASSET_SCHEMA_FILE,
    LEGACY_ASSET_TABLES,
    ORPHANED_ASSET_SCAFFOLDING,
    PENDING_ASSET_ROOTS,
    REPO,
    asset_backend_py_files,
    asset_scaffolding_files,
    relative,
)


def test_every_canonical_root_exists_or_is_declared_pending():
    roots = set(ALL_ASSET_CODE_ROOTS) | {ASSET_SCHEMA_FILE}
    missing = [relative(root) for root in roots
               if not root.exists() and root not in PENDING_ASSET_ROOTS]
    assert not missing, (
        "Raíces de Activos que no existen y no están declaradas pendientes "
        f"(¿ruta mal escrita?): {missing}")


def test_pending_roots_that_now_exist_must_be_undeclared():
    built = [f"{relative(root)} ({item})" for root, item in PENDING_ASSET_ROOTS.items()
             if root.exists()]
    assert not built, (
        "Estas raíces ya existen: quítalas de PENDING_ASSET_ROOTS para que "
        f"las guardias las revisen: {built}")


def test_pending_roots_name_the_item_that_builds_them():
    for root, item in PENDING_ASSET_ROOTS.items():
        assert re.fullmatch(r"SDLC-[A-Z]+-\d{3}", item), (relative(root), item)


def test_existing_code_roots_are_not_empty():
    empty = [relative(root) for root in ALL_ASSET_CODE_ROOTS
             if root.is_dir() and not any(root.rglob("*.py"))]
    assert not empty, f"Raíces de Activos sin código (escaneo vacío): {empty}"


def test_orphaned_scaffolding_entries_point_to_real_files():
    stale = [entry for entry in ORPHANED_ASSET_SCAFFOLDING if not (REPO / entry).is_file()]
    assert not stale, (
        "ORPHANED_ASSET_SCAFFOLDING lista archivos que no existen (relativos "
        f"a pos_spj_v13.4/; si se borraron, quítalos de la lista): {stale}")


def test_orphaned_scaffolding_covers_every_asset_use_case_outside_eam_roots():
    expected = {
        "backend/application/commands/asset_commands.py",
        "backend/application/queries/asset_query_service.py",
        "backend/application/use_cases/create_asset_use_case.py",
        "backend/application/use_cases/schedule_maintenance_use_case.py",
        "backend/application/use_cases/complete_maintenance_use_case.py",
    }
    present = {entry for entry in expected if (REPO / entry).is_file()}
    assert present <= set(ORPHANED_ASSET_SCAFFOLDING), (
        f"Andamiaje sin vigilar: {sorted(present - set(ORPHANED_ASSET_SCAFFOLDING))}")


def test_backend_scans_include_orphaned_scaffolding():
    scanned = {relative(path) for path in asset_backend_py_files()}
    scaffolding = {relative(path) for path in asset_scaffolding_files()}
    assert scaffolding, "asset_scaffolding_files() no devuelve nada"
    assert scaffolding <= scanned, (
        f"Las guardias de backend no escanean el andamiaje: {sorted(scaffolding - scanned)}")


# Código de producción (fuera de migrations/ y tests/).
_PRODUCTION_ROOTS = ("backend", "frontend", "scripts", "tools", "utils", "security", "installer")


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def _python_sources() -> list[Path]:
    files = list(REPO.glob("*.py"))
    for top in _PRODUCTION_ROOTS:
        for path in (REPO / top).rglob("*.py"):
            if not any(part in {"__pycache__", ".venv", "venv"} for part in path.parts):
                files.append(path)
    return files


def test_no_code_outside_migrations_reads_or_writes_legacy_asset_tables():
    names = "|".join(re.escape(table) for table in LEGACY_ASSET_TABLES)
    pattern = re.compile(
        rf"\b(?:FROM|INTO|UPDATE|JOIN|TABLE|EXISTS)\s+[\"`\[]?(?:{names})\b(?!\.)")
    offenders = []
    for path in _python_sources():
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            source = path.read_text(encoding="latin-1")
        if not pattern.search(source):
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        docstrings = _docstring_ids(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and id(node) not in docstrings and pattern.search(node.value):
                offenders.append(f"{relative(path)}:{node.lineno}")
    assert not offenders, (
        "Código fuera de migrations/ usa tablas legacy de activos "
        f"({', '.join(LEGACY_ASSET_TABLES)}); la fuente es el EAM:\n" + "\n".join(offenders))


# Únicos archivos de migrations/ que pueden nombrar las tablas legacy: la 414
# que las retira y la especificación generada del corte UUID (la omite si no
# existe la tabla; se regenera con su herramienta, no a mano).
_MIGRATIONS_ALLOWED_TO_NAME_LEGACY = {
    "migrations/standalone/414_retire_legacy_asset_tables.py",
    "migrations/standalone/_cutover_spec_generated.py",
}


def test_no_migration_or_schema_creates_legacy_asset_tables():
    """SDLC-ASSET-004 (decisión 2026-11-20): las tablas legacy no vuelven."""
    names = "|".join(re.escape(table) for table in LEGACY_ASSET_TABLES)
    create = re.compile(
        rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`\[]?(?:{names})\b(?!\.)",
        re.IGNORECASE)
    roots = [REPO / "migrations", REPO / "backend" / "infrastructure" / "db" / "schema"]
    offenders = []
    for root in roots:
        for path in root.rglob("*.py"):
            if "__pycache__" in path.parts or relative(path) in _MIGRATIONS_ALLOWED_TO_NAME_LEGACY:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if create.search(text):
                offenders.append(relative(path))
    assert not offenders, f"vuelven a crear tablas legacy de activos: {offenders}"
