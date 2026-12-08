"""
test_migration_audit.py — v13.4
Verifica que el script de auditoría de migraciones funciona correctamente.

SDLC-CORE-004: el script buscaba `scripts/` en la raíz del repositorio y leía el
shim `migrations/engine.py`; ahora vive en `pos_spj_v13.4/scripts/` y lee el
motor real. Los huérfanos históricos (030, 032, 034, 048, ...) se borraron.
"""
import importlib.util
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]          # pos_spj_v13.4/


def _load_audit_script():
    script_path = PKG / "scripts" / "audit_migrations.py"
    spec = importlib.util.spec_from_file_location("audit_migrations", script_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scan_standalone_finds_files():
    nums = _load_audit_script().scan_standalone()
    assert len(nums) > 0
    for numero in ("030", "032", "053", "054", "154", "505", "506"):
        assert numero in nums, numero


def test_scan_engine_reads_the_real_engine():
    registered = _load_audit_script().scan_engine()
    for numero in ("030", "051", "052", "053", "054", "505", "506"):
        assert numero in registered, numero
    assert registered["505"] == "migrations.standalone.505_inventory_ledger_line_unit_id"


def test_no_unregistered_files_nor_loose_sql():
    mod = _load_audit_script()
    assert mod.unregistered_files() == []
    assert mod.loose_sql_files() == []


def test_new_migrations_053_054_have_run():
    """053 y 054 deben tener función run()."""
    base = PKG / "migrations" / "standalone"
    for fname in ["053_meat_production_tables.py", "054_sync_improvements_orphan.py"]:
        path = base / fname
        assert path.exists(), f"{fname} no existe"
        assert "def run(" in path.read_text(encoding="utf-8"), f"{fname} no tiene función run()"
