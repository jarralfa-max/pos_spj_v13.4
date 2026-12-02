"""SDLC-ARQ-PERM-006 — matriz de permisos de los perfiles de referencia.

La matriz se genera con un script reproducible a partir de los roles y
concesiones reales (base nacida limpia) y del catálogo; no crea roles.
"""
from __future__ import annotations

from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[3]
DOC = APP_ROOT / "docs" / "sdlc" / "arquitectura" / "matriz-permisos-perfiles.md"
PERFILES = ("Cajero", "Supervisor de caja", "Gerente", "Logística", "Compras", "Almacén",
            "Producción", "Finanzas", "Administración")


@pytest.fixture(scope="module")
def clean_db():
    from scripts.permission_reference_matrix import bootstrap_clean_db
    conn = bootstrap_clean_db()
    yield conn
    conn.close()


def test_el_documento_existe_y_lo_genera_el_script():
    texto = DOC.read_text(encoding="utf-8")
    assert "scripts/permission_reference_matrix.py" in texto
    for perfil in PERFILES:
        assert f"### {perfil}" in texto


def test_la_generacion_es_reproducible_y_no_escribe(clean_db):
    from scripts.permission_reference_matrix import build_matrix
    antes = clean_db.execute("SELECT COUNT(*) FROM roles").fetchone()[0], \
        clean_db.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0]
    uno = build_matrix(clean_db, source="x")
    dos = build_matrix(clean_db, source="x")
    despues = clean_db.execute("SELECT COUNT(*) FROM roles").fetchone()[0], \
        clean_db.execute("SELECT COUNT(*) FROM rol_permisos").fetchone()[0]
    assert uno == dos
    assert antes == despues


def test_los_perfiles_solo_usan_roles_que_existen(clean_db):
    from scripts.permission_reference_matrix import PROFILE_ROLES
    roles = {r[0] for r in clean_db.execute("SELECT nombre FROM roles")}
    assert [p.name for p in PROFILE_ROLES] == list(PERFILES)
    for perfil in PROFILE_ROLES:
        assert set(perfil.roles) <= roles, perfil.name


def test_el_cajero_refleja_sus_concesiones_reales(clean_db):
    from scripts.permission_reference_matrix import build_matrix, role_grants
    grants = role_grants(clean_db)
    assert "ver" in grants["cajero"]["POS"]
    texto = build_matrix(clean_db, source="x")
    detalle = texto.split("### Cajero", 1)[1].split("###", 1)[0]
    assert "`POS`:" in detalle
    # Un perfil sin rol no recibe permisos inventados.
    sin_rol = texto.split("### Finanzas", 1)[1].split("###", 1)[0]
    assert "Sin rol" in sin_rol
