"""Matriz de permisos de los perfiles de referencia (SDLC-ARQ-PERM-006).

`docs/sdlc/inputs/requisitos-arquitectura.md` §3 pide documentar una matriz
para cajero, supervisor de caja, gerente, logística, compras, almacén,
producción, finanzas y administración, DERIVADA de la configuración existente.
Son perfiles de ANÁLISIS: este script no crea roles ni concede nada.

De dónde sale cada dato (nada se escribe a mano):

* Vocabulario: `CANONICAL_MODULE_PERMISSIONS` (catálogo de permisos).
* Roles y concesiones: `roles` + `rol_permisos` de una base nacida limpia
  (`m000_base_schema` + el motor de migraciones, en memoria), o de la base que
  se indique con ``--db`` abierta en SÓLO LECTURA.
* Perfil → rol: `PROFILE_ROLES`. Sólo se asocia un rol sembrado cuyo nombre o
  descripción sembrada corresponde al perfil; un perfil sin rol queda vacío
  (es una brecha de la configuración, no se inventa).

Uso:
    python scripts/permission_reference_matrix.py              # imprime
    python scripts/permission_reference_matrix.py --write      # actualiza el doc
    python scripts/permission_reference_matrix.py --db copia.db
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DOC_PATH = ROOT / "docs" / "sdlc" / "arquitectura" / "matriz-permisos-perfiles.md"


@dataclass(frozen=True)
class Profile:
    name: str
    roles: tuple[str, ...]
    note: str


#: Perfil de referencia → roles sembrados que lo representan. El orden es el
#: de §3. Las notas dicen por qué se asoció (o no) cada rol.
PROFILE_ROLES: tuple[Profile, ...] = (
    Profile("Cajero", ("cajero",), "Rol sembrado `cajero` («Ventas, caja y clientes»)."),
    Profile("Supervisor de caja", (), "Ningún rol sembrado lo representa."),
    Profile("Gerente", ("gerente",), "Rol sembrado `gerente`."),
    Profile("Logística", ("repartidor",),
            "Aproximado: el único rol sembrado del área es `repartidor` («Solo módulo "
            "delivery»); no hay rol de operación logística."),
    Profile("Compras", ("almacen",),
            "Aproximado: `almacen` («Inventario, compras y recepción») es el único rol "
            "sembrado con Compras; no hay rol de compras propio."),
    Profile("Almacén", ("almacen",), "Rol sembrado `almacen`."),
    Profile("Producción", (), "Ningún rol sembrado lo representa."),
    Profile("Finanzas", (), "Ningún rol sembrado lo representa."),
    Profile("Administración", ("admin", "system_owner"),
            "Roles reservados de acceso total (`principals.FULL_ACCESS_ROLE_NAMES`): "
            "reciben el comodín `*`, sus filas no limitan nada."),
)


def bootstrap_clean_db() -> sqlite3.Connection:
    """Base nacida limpia en memoria: lo que trae una instalación nueva."""
    import logging

    import migrations.m000_base_schema as base
    from migrations import engine

    logging.disable(logging.CRITICAL)
    try:
        conn = sqlite3.connect(":memory:")
        base.up(conn)
        conn.commit()
        engine.up(conn)
        conn.commit()
    finally:
        logging.disable(logging.NOTSET)
    return conn


def open_read_only(path: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True)


def role_grants(conn) -> dict[str, dict[str, set[str]]]:
    """``rol -> MODULO -> {acciones concedidas}`` (sólo `permitido=1`)."""
    salida: dict[str, dict[str, set[str]]] = {}
    for nombre, modulo, accion in conn.execute(
            "SELECT r.nombre, p.modulo, p.accion FROM rol_permisos p"
            " JOIN roles r ON r.id = p.rol_id WHERE p.permitido = 1"):
        salida.setdefault(str(nombre), {}).setdefault(
            str(modulo).strip().upper(), set()).add(str(accion).strip().lower())
    return salida


def build_matrix(conn, *, source: str) -> str:
    from backend.application.security.permission_catalog import CANONICAL_MODULE_PERMISSIONS
    from backend.security.permissions.principals import is_full_access_role

    grants = role_grants(conn)
    roles_sembrados = sorted(str(r[0]) for r in conn.execute("SELECT nombre FROM roles"))
    catalogo = {m: set(a) for m, a in CANONICAL_MODULE_PERMISSIONS.items()}

    def concedidas(perfil: Profile, modulo: str) -> set[str] | None:
        """``None`` = acceso total por rol reservado."""
        if any(is_full_access_role(r) for r in perfil.roles):
            return None
        acciones: set[str] = set()
        for rol in perfil.roles:
            acciones |= grants.get(rol, {}).get(modulo, set())
        return acciones & catalogo.get(modulo, set())

    out: list[str] = []
    w = out.append
    w("# Matriz de permisos — perfiles de referencia")
    w("")
    w("> Generado por `scripts/permission_reference_matrix.py` (SDLC-ARQ-PERM-006). "
      "No editar a mano: vuelva a generarlo con `--write`.")
    w(f"> Fuente de roles y concesiones: {source}.")
    w("")
    w("Perfiles de **análisis** (`requisitos-arquitectura.md` §3): no se crean roles ni "
      "se conceden permisos a partir de este documento. Los permisos finales se derivan "
      "de la configuración existente y de una política aprobada.")
    w("")
    w(f"Roles presentes: {', '.join(f'`{r}`' for r in roles_sembrados)}.")
    w("")
    w("## Perfil → rol")
    w("")
    w("| Perfil | Rol(es) | Nota |")
    w("|---|---|---|")
    for p in PROFILE_ROLES:
        roles = ", ".join(f"`{r}`" for r in p.roles) or "—"
        w(f"| {p.name} | {roles} | {p.note} |")
    w("")
    w("## Resumen por módulo (acciones concedidas / acciones del catálogo)")
    w("")
    w("`*` = acceso total por rol reservado · `—` = sin rol que represente el perfil.")
    w("")
    w("| Módulo | " + " | ".join(p.name for p in PROFILE_ROLES) + " |")
    w("|---|" + "---|" * len(PROFILE_ROLES))
    for modulo in sorted(catalogo):
        celdas = []
        for p in PROFILE_ROLES:
            if not p.roles:
                celdas.append("—")
                continue
            got = concedidas(p, modulo)
            celdas.append("*" if got is None else f"{len(got)}/{len(catalogo[modulo])}")
        w(f"| `{modulo}` | " + " | ".join(celdas) + " |")
    w("")
    w("## Detalle por perfil")
    for p in PROFILE_ROLES:
        w("")
        w(f"### {p.name}")
        w("")
        if not p.roles:
            w("Sin rol en la configuración actual: brecha a cubrir con una política aprobada.")
            continue
        if any(is_full_access_role(r) for r in p.roles):
            w("Acceso total (comodín `*`) por rol reservado.")
            continue
        for modulo in sorted(catalogo):
            got = concedidas(p, modulo)
            if got:
                w(f"- `{modulo}`: " + ", ".join(f"`{a}`" for a in sorted(got)))
    w("")
    w("## Concesiones guardadas fuera del catálogo")
    w("")
    w("Filas `permitido=1` cuyo módulo/acción ya no está en el catálogo (inertes o heredadas).")
    w("")
    huerfanas = False
    for rol in sorted(grants):
        if is_full_access_role(rol):
            continue
        filas = sorted(f"{m}.{a}" for m, acts in grants[rol].items() for a in acts
                       if a not in catalogo.get(m, set()))
        if filas:
            huerfanas = True
            w(f"- `{rol}`: " + ", ".join(f"`{c}`" for c in filas))
    if not huerfanas:
        w("Ninguna.")
    w("")
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", help="Base a leer en sólo lectura (por omisión, una "
                                     "base nacida limpia en memoria)")
    parser.add_argument("--write", action="store_true", help=f"Escribe {DOC_PATH.name}")
    args = parser.parse_args(argv)
    if args.db:
        conn, source = open_read_only(args.db), f"`{Path(args.db).name}` (sólo lectura)"
    else:
        conn, source = bootstrap_clean_db(), "base nacida limpia (m000 + motor de migraciones)"
    try:
        texto = build_matrix(conn, source=source)
    finally:
        conn.close()
    if args.write:
        DOC_PATH.write_text(texto, encoding="utf-8", newline="\n")
        print(f"Escrito {DOC_PATH}")
    else:
        sys.stdout.write(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
