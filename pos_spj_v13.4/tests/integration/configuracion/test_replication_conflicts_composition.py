"""La composición REAL de Configuración cablea los conflictos de replicación
(SDLC-SYNC-002, reparación de merge).

POR QUÉ ESTE ARCHIVO EXISTE
----------------------------
`f6e725f2` añadió a `build_configuracion_view` la query y el caso de uso de
resolución de conflictos de replicación. Un merge posterior conservó los
imports pero perdió los dos argumentos: el presenter recibía `None`, la
pestaña Offline mostraba "sin conflictos" con sobres en CONFLICTO y resolver
respondía "no disponible". Las pruebas de backend seguían verdes porque
construyen el caso de uso a mano; sólo la composición real lo delata.

Estas pruebas van por `build_configuracion_view` sobre una base migrada por
el motor real, sin construir nada a mano.
"""

from __future__ import annotations

import importlib
import os
import sqlite3

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)

from backend.application.configuracion.permissions import ConfiguracionPermissions  # noqa: E402
from backend.application.sync.replication_conflicts import (  # noqa: E402
    ACCEPT_REMOTE,
    RETRY_LOCAL,
)
from backend.shared.ids import new_uuid  # noqa: E402
from frontend.desktop.modules.configuracion.configuracion_routes import (  # noqa: E402
    build_configuracion_view,
)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def conn():
    import migrations.m000_base_schema as base
    from migrations import engine as migrator

    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    base.up(c)
    c.commit()
    migrator.up(c)
    c.commit()
    # Idempotente: garantiza el motor de replicación aunque la lista del
    # motor cambie de forma.
    importlib.import_module("migrations.standalone.350_replication_engine").run(c)
    c.commit()
    yield c
    c.close()


class _Session:
    def __init__(self, permissions) -> None:
        self.user_id = new_uuid()
        self.is_active = True
        self.active_branch_id = "branch-1"
        self._permissions = set(permissions)

    def tiene_permiso(self, code: str) -> bool:
        return code in self._permissions

    def es_admin(self) -> bool:
        return False


def _all_permissions() -> set:
    return {p for p in vars(ConfiguracionPermissions).values() if isinstance(p, str)}


def _presenter(conn, permissions):
    view = build_configuracion_view(connection=conn, session_context=_Session(permissions))
    return view._presenter


def _conflicto(conn) -> str:
    """Un sobre en CONFLICTO, como lo deja el motor de replicación."""
    estacion, sobre = new_uuid(), new_uuid()
    conn.execute("INSERT INTO replication_stations (id, branch_id, created_at, updated_at)"
                 " VALUES (?,?,'t','t')", (estacion, new_uuid()))
    conn.execute(
        "INSERT INTO replication_envelopes (id, station_id, source, source_row_id, event_id,"
        " event_type, operation_id, aggregate_type, aggregate_id, sequence_no,"
        " aggregate_version, content_hash, envelope_json, state, last_error, created_at)"
        " VALUES (?,?,'sales',?,?,'SALE_COMPLETED',?,'sales.sale',?,1,1,'h','{}','CONFLICT',"
        "'AGGREGATE_VERSION_REGRESSION','t')",
        (sobre, estacion, new_uuid(), new_uuid(), new_uuid(), new_uuid()))
    conn.commit()
    return sobre


def _estado(conn, sobre) -> str:
    return conn.execute(
        "SELECT state FROM replication_envelopes WHERE id=?", (sobre,)).fetchone()[0]


def test_the_composition_hands_the_presenter_a_query_and_a_resolver(app, conn):
    presenter = _presenter(conn, _all_permissions())
    assert presenter._replication_conflict_query is not None
    assert presenter._resolve_replication_conflict_uc is not None


def test_pending_conflicts_are_listed_through_the_real_composition(app, conn):
    sobre = _conflicto(conn)
    filas = _presenter(conn, _all_permissions()).list_replication_conflicts()
    assert [f.envelope_id for f in filas] == [sobre]
    assert filas[0].error == "AGGREGATE_VERSION_REGRESSION"


@pytest.mark.parametrize("estrategia, esperado", [(RETRY_LOCAL, "RETRY"), (ACCEPT_REMOTE, "SYNCED")])
def test_a_conflict_is_resolved_through_the_real_composition(app, conn, estrategia, esperado):
    sobre = _conflicto(conn)
    ok, mensaje = _presenter(conn, _all_permissions()).resolve_replication_conflict(
        envelope_id=sobre, strategy=estrategia, reason="Revisado con el central")
    assert ok, mensaje
    assert _estado(conn, sobre) == esperado
    rastro = conn.execute(
        "SELECT COUNT(*) FROM audit_logs WHERE entidad_id=?", (sobre,)).fetchone()[0]
    assert rastro == 1


def test_resolving_requires_offline_gestionar_from_the_session(app, conn):
    """El caso de uso recibe la política de la SESIÓN, no una permisiva."""
    sobre = _conflicto(conn)
    sin_gestionar = _all_permissions() - {ConfiguracionPermissions.OFFLINE_GESTIONAR}
    ok, _ = _presenter(conn, sin_gestionar).resolve_replication_conflict(
        envelope_id=sobre, strategy=ACCEPT_REMOTE, reason="Sin permiso")
    assert not ok
    assert _estado(conn, sobre) == "CONFLICT"
