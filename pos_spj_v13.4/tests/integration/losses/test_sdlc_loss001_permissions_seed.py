"""SDLC-LOSS-001 — migración 397: los permisos de merma llegan a los roles
(decisión del responsable 2026-11-20: «siembra los permisos de merma a los
roles»). Otorgable ≠ otorgado: sin esto nadie salvo el comodín de `admin`
podía aprobar.

- `system_owner` y `admin`: todo `MERMA.*`.
- `gerente`: reportar, revisar, aprobar, aprobar sobre límite (el 5 % «requiere
  gerente»), rechazar, aplicar a inventario y valorizar (aprobar descarga y valúa).
- `cajero` y `almacen` (quien registra): sólo reportar y enviar.
- La segregación sigue: quien reporta no aprueba su propia merma aunque tenga
  el permiso (`test_sdlc_loss001_approval_flow.py::test_quien_reporta_no_aprueba`).
"""
from __future__ import annotations

import importlib
import sqlite3

import pytest

from backend.application.losses.permissions import ALL_LOSS_PERMISSIONS

_migracion = importlib.import_module("migrations.standalone.397_seed_losses_role_permissions")
_ROLES = ("admin", "system_owner", "gerente", "cajero", "almacen", "solo_lectura")


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(
        """
        CREATE TABLE roles (id TEXT NOT NULL PRIMARY KEY, nombre TEXT NOT NULL,
            descripcion TEXT, activo INTEGER DEFAULT 1);
        CREATE TABLE rol_permisos (id TEXT NOT NULL PRIMARY KEY, rol_id TEXT NOT NULL,
            modulo TEXT NOT NULL, accion TEXT NOT NULL, permitido INTEGER DEFAULT 1,
            UNIQUE(rol_id, modulo, accion));
        """)
    for rol in _ROLES:
        c.execute("INSERT INTO roles (id, nombre) VALUES (?,?)", (f"id-{rol}", rol))
    c.commit()
    yield c
    c.close()


def _codigos(conn, rol):
    return {f"{m}.{a}" for m, a in conn.execute(
        "SELECT rp.modulo, rp.accion FROM rol_permisos rp JOIN roles r ON r.id = rp.rol_id"
        " WHERE r.nombre=? AND rp.modulo='MERMA' AND rp.permitido=1", (rol,))}


def test_cada_rol_recibe_lo_esperado(conn):
    _migracion.run(conn)
    _migracion.run(conn)  # idempotente

    assert _codigos(conn, "system_owner") == set(ALL_LOSS_PERMISSIONS)
    assert _codigos(conn, "admin") == set(ALL_LOSS_PERMISSIONS)
    gerente = _codigos(conn, "gerente")
    assert {"MERMA.aprobar", "MERMA.aprobar_sobre_limite", "MERMA.rechazar",
            "MERMA.revisar", "MERMA.inventario.aplicar", "MERMA.valorizar",
            "MERMA.reportar", "MERMA.enviar", "MERMA.pendientes.ver"} <= gerente
    for rol in ("cajero", "almacen"):
        assert _codigos(conn, rol) == {"MERMA.reportar", "MERMA.enviar", "MERMA.registro.ver"}
    assert _codigos(conn, "solo_lectura") == set()


def test_quien_reporta_no_aprueba(conn):
    _migracion.run(conn)
    for rol in ("cajero", "almacen"):
        codigos = _codigos(conn, rol)
        assert "MERMA.aprobar" not in codigos and "MERMA.aprobar_sobre_limite" not in codigos


def test_un_rol_ausente_se_omite_no_se_crea(conn):
    conn.execute("DELETE FROM roles WHERE nombre='almacen'")
    _migracion.run(conn)
    assert conn.execute("SELECT COUNT(*) FROM roles WHERE nombre='almacen'").fetchone()[0] == 0

