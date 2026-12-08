"""
audit_migrations.py — pos_spj v13.4
Compara `migrations/standalone/` con la lista `MIGRATIONS` del motor.

El motor vive en `backend/infrastructure/db/migrations/engine.py`
(`migrations/engine.py` es sólo un shim, SDLC-CORE-008). La comparación es por
módulo, no por número: dos archivos pueden compartir número y sólo uno estar
registrado (era el caso de 172/173, SDLC-CORE-004).

Uso:
    python scripts/audit_migrations.py
    python scripts/audit_migrations.py --verbose
"""
import argparse
import re
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent          # pos_spj_v13.4/
MIGRATIONS_DIR = PKG / "migrations"
STANDALONE_DIR = MIGRATIONS_DIR / "standalone"
ENGINE_FILE = PKG / "backend" / "infrastructure" / "db" / "migrations" / "engine.py"

#: Archivos que existen sin registrar a propósito (igual que
#: tests/architecture/test_standalone_migrations_registered.py::RETIRADAS).
EXCEPTIONS = {"200_uuid_identity_cutover.py"}

_ENTRY = re.compile(r'_Migration\(\s*"(?P<version>[^"]+)"\s*,\s*"(?P<module>[^"]+)"\s*\)')


def scan_standalone():
    """{número: [archivos]} de `migrations/standalone/` (sin los `_privados`)."""
    nums = {}
    for f in sorted(STANDALONE_DIR.iterdir()):
        if not f.name.endswith(".py") or f.name.startswith("_"):
            continue
        m = re.match(r"^(\d+)_", f.name)
        if m:
            nums.setdefault(m.group(1), []).append(f.name)
    return nums


def scan_engine():
    """{versión: módulo} registrados en `MIGRATIONS` del motor."""
    if not ENGINE_FILE.exists():
        return {}
    content = ENGINE_FILE.read_text(encoding="utf-8")
    return {m.group("version"): m.group("module") for m in _ENTRY.finditer(content)}


def unregistered_files():
    """Archivos de `standalone/` cuyo módulo no está en `MIGRATIONS`."""
    modules = set(scan_engine().values())
    return sorted(
        f for files in scan_standalone().values() for f in files
        if f"migrations.standalone.{f[:-3]}" not in modules and f not in EXCEPTIONS)


def loose_sql_files():
    """`.sql` dentro de `migrations/`: el motor sólo ejecuta módulos Python."""
    return sorted(p.relative_to(PKG).as_posix() for p in MIGRATIONS_DIR.rglob("*.sql"))


def main():
    parser = argparse.ArgumentParser(description="Audita migraciones del proyecto")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    nums = scan_standalone()
    engine = scan_engine()
    duplicates = {n: fs for n, fs in nums.items() if len(fs) > 1}
    missing_files = sorted(
        v for v, mod in engine.items()
        if mod.startswith("migrations.standalone.")
        and not (STANDALONE_DIR / f"{mod.rsplit('.', 1)[1]}.py").exists())
    unregistered = unregistered_files()
    loose = loose_sql_files()
    ok = not (missing_files or unregistered or loose)

    print("=== AUDITORÍA DE MIGRACIONES — pos_spj v13.4 ===\n")
    print(f"  Directorio: {STANDALONE_DIR}")
    print(f"  Motor:      {ENGINE_FILE}")
    print(f"  Archivos en standalone: {sum(len(f) for f in nums.values())}")
    print(f"  Registradas en el motor: {len(engine)}\n")

    if duplicates:
        print(f"[AVISO] Números compartidos por varios archivos ({len(duplicates)}):")
        for n, files in sorted(duplicates.items()):
            print(f"  [{n}] {', '.join(files)}")
    if unregistered:
        print(f"\n[CRÍTICO] En standalone pero NO registradas ({len(unregistered)}):")
        for f in unregistered:
            print(f"  {f}")
    if missing_files:
        print(f"\n[CRÍTICO] Registradas sin archivo ({len(missing_files)}):")
        for v in missing_files:
            print(f"  {v}: {engine[v]}")
    if loose:
        print(f"\n[CRÍTICO] Archivos .sql sueltos ({len(loose)}):")
        for f in loose:
            print(f"  {f}")

    if args.verbose:
        print("\n=== ORDEN DEL MOTOR ===")
        for v, mod in engine.items():
            print(f"  {v}: {mod}")

    print(f"\n{'[OK] Auditoría sin problemas críticos' if ok else '[FALLO] Se encontraron problemas críticos'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
