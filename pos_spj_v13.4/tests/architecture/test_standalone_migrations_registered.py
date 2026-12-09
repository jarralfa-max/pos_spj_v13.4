"""Toda migración standalone nueva está registrada en `migrations/engine.py`.

Integración ronda 1 (2026-11-13): al resolver los conflictos de los PR #337-#346
se tomó un solo lado de `engine.py` y quedaron sin registrar 354, 357, 358, 359,
360, 368, 374, 380, 381, 388 y 392 — los archivos existían, pero el motor nunca
los corría. `tests/test_migration_audit.py` no lo detectaba: sólo comprueba que
los escáneres de `scripts/audit_migrations.py` encuentran archivos, no que todo
archivo esté registrado.

Desde SDLC-CORE-004 (2026-12-07) la regla cubre TODO `migrations/standalone/`:
los huérfanos históricos (030, 032, 034, 048, 066, 076, 077, 093-095) se
borraron y 172/173 de Inventario se registraron como 505/506. Un archivo que
existe a propósito sin registrar va en ``RETIRADAS`` con la entrada del
`MIGRATION_LOG.md` que lo decide. Tampoco quedan `.sql` sueltos en
`migrations/`: el motor sólo ejecuta módulos Python.
"""
from __future__ import annotations

import re
from pathlib import Path

from migrations.engine import MIGRATIONS

PKG = Path(__file__).resolve().parents[2]
STANDALONE = PKG / "migrations" / "standalone"
DESDE = 0
#: archivo -> motivo (entrada del MIGRATION_LOG que lo decide).
RETIRADAS: dict[str, str] = {
    "200_uuid_identity_cutover.py": (
        "corte UUID destructivo; se ejecuta sólo con su bandera, nunca desde el "
        "motor (tests/architecture/test_uuid_cutover_migration_gated.py; "
        "MIGRATION_LOG, SDLC-CORE-004)"),
}


def _archivos_desde(desde: int) -> dict[str, str]:
    """archivo -> módulo, para cada migración numerada desde ``desde``."""
    out = {}
    for ruta in STANDALONE.glob("*.py"):
        m = re.match(r"^(\d{3})_\w+\.py$", ruta.name)
        if m and int(m.group(1)) >= desde:
            out[ruta.name] = f"migrations.standalone.{ruta.stem}"
    return out


def test_every_standalone_migration_is_registered():
    registradas = {m.module for m in MIGRATIONS}
    faltan = sorted(
        nombre for nombre, mod in _archivos_desde(DESDE).items()
        if nombre not in RETIRADAS and mod not in registradas
    )
    assert not faltan, f"migraciones sin registrar en engine.py: {faltan}"


def test_the_exceptions_still_exist():
    """Una excepción sin archivo es una línea muerta: se borra con él."""
    sobran = sorted(n for n in RETIRADAS if not (STANDALONE / n).exists())
    assert not sobran, f"RETIRADAS nombra archivos que ya no existen: {sobran}"


def test_no_two_registered_migrations_share_a_version():
    versiones = [m.version for m in MIGRATIONS]
    repetidas = sorted({v for v in versiones if versiones.count(v) > 1})
    assert not repetidas, f"versiones repetidas en engine.MIGRATIONS: {repetidas}"


def test_no_loose_sql_files_in_migrations():
    sueltos = sorted(p.relative_to(PKG).as_posix()
                     for p in (PKG / "migrations").rglob("*.sql"))
    assert not sueltos, f"archivos .sql que el motor no ejecuta: {sueltos}"


def test_the_sqlite_lane_stays_in_numeric_order():
    """`up()` corre las pendientes en el orden de la lista (SDLC-CORE-004, decisión
    2026-12-09: una estación que salta al máximo recibe las intermedias en orden
    numérico). Antes se exigía sólo desde 354; la lista entera ya está ordenada."""
    numericas = [int(m.version) for m in MIGRATIONS if m.version.isdigit()]
    assert numericas == sorted(numericas), "engine.MIGRATIONS debe ir en orden numérico"
