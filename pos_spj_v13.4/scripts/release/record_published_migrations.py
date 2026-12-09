"""Registra las migraciones publicadas antes de etiquetar una versión (SDLC-CORE-004).

    cd pos_spj_v13.4
    python scripts/release/record_published_migrations.py vX.Y.Z

Reescribe el bloque marcado de `backend/infrastructure/db/migrations/published.py`
con la etiqueta y las versiones numéricas registradas HOY en `engine.MIGRATIONS`.
Lo corre el responsable en el commit que va a etiquetar (ver el docstring de
ese archivo). No toca git ni ninguna base.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
PUBLISHED_FILE = PACKAGE_ROOT / "backend" / "infrastructure" / "db" / "migrations" / "published.py"
_BLOCK = re.compile(
    r"(# --- inicio: lo reescribe scripts/release/record_published_migrations\.py ---\n)"
    r".*?(# --- fin ---\n)", re.S)
_TAG = re.compile(r"^v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def render_block(tag: str, versions) -> str:
    ordered = sorted({str(v) for v in versions if str(v).isdigit()}, key=int)
    lines = [f"PUBLISHED_TAG: str | None = {tag!r}",
             "PUBLISHED_VERSIONS: frozenset[str] = frozenset({"]
    for i in range(0, len(ordered), 12):
        lines.append("    " + " ".join(f'"{v}",' for v in ordered[i:i + 12]))
    lines.append("})")
    return "\n".join(lines) + "\n"


def record(tag: str, versions, path: Path = PUBLISHED_FILE) -> None:
    if not _TAG.match(tag):
        raise SystemExit(f"Etiqueta inválida: {tag!r} (se espera vX.Y.Z)")
    source = path.read_text(encoding="utf-8")
    if not _BLOCK.search(source):
        raise SystemExit(f"No se encontró el bloque marcado en {path}")
    body = render_block(tag, versions)
    path.write_text(_BLOCK.sub(lambda m: m.group(1) + body + m.group(2), source, count=1),
                    encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    if str(PACKAGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PACKAGE_ROOT))
    from migrations.engine import MIGRATIONS

    record(argv[0], [m.version for m in MIGRATIONS])
    print(f"{PUBLISHED_FILE}: {argv[0]}, "
          f"{sum(1 for m in MIGRATIONS if m.version.isdigit())} versiones publicadas")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
