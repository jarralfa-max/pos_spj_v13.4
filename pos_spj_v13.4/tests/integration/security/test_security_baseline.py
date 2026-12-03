"""Inventario inicial de seguridad (SDLC-SYNC-006, caso 8, DV4).

Primera corrida: una foto por rol, usuario y asignación, todas con
`baseline=true` y el mismo `baseline_run_id`; segunda: ninguna. Sin
contraseñas. El ciclo periódico de la estación lo dispara una sola vez.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from backend.application.security.security_baseline import SecurityBaselineUseCase
from backend.application.sync.replication_outbox import (
    MissingReplicationTransport,
    ReplicationOutboxService,
)
from backend.infrastructure.sync.station_transport import (
    StationTransportConfig,
    run_station_replication,
)
from backend.shared.ids import SYSTEM_ROLE_UUIDS, new_uuid

ESTACION = "01900000-0000-7000-8000-00000000e002"
SUCURSAL = "01900000-0000-7000-8000-000000000001"
T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path):
    from migrations.engine import up

    c = sqlite3.connect(tmp_path / "erp.sqlite")
    c.row_factory = sqlite3.Row
    up(c)
    uid = new_uuid()
    c.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
              " activo, intentos_fallidos) VALUES (?,?,?,?,?,?,1,2)",
              (uid, "Ana", "ana", "$argon2$secreto", "cajero", SUCURSAL))
    c.execute("INSERT INTO user_role_assignments (id, user_id, role_id, scope_type, scope_id,"
              " status, reason, created_at) VALUES (?,?,?,'ORG_UNIT',?,'ACTIVE','x','2026-01-01')",
              (new_uuid(), uid, SYSTEM_ROLE_UUIDS["gerente"], SUCURSAL))
    c.commit()
    yield c
    c.close()


def _outbox(conn):
    return [json.loads(r[0]) for r in conn.execute(
        "SELECT payload_json FROM security_outbox ORDER BY rowid")]


def test_first_run_writes_every_aggregate_once_and_marks_the_station(conn):
    ReplicationOutboxService.register_station(conn, station_id=ESTACION, branch_id=SUCURSAL,
                                              now=T0)
    roles = conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0]
    usuarios = conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
    escritas = SecurityBaselineUseCase().run(conn, ESTACION, now=T0)
    assert escritas == roles + usuarios + 1

    sobres = _outbox(conn)
    assert len(sobres) == escritas
    assert {s["payload"]["baseline"] for s in sobres} == {True}
    assert len({s["payload"]["baseline_run_id"] for s in sobres}) == 1
    # Dependencias primero: roles, luego usuarios, luego asignaciones.
    nombres = [s["event_name"] for s in sobres]
    assert nombres == (["SECURITY_ROLE_SNAPSHOT"] * roles + ["SECURITY_USER_SNAPSHOT"] * usuarios
                       + ["SECURITY_ROLE_ASSIGNMENT_SNAPSHOT"])
    texto = " ".join(r[0] for r in conn.execute("SELECT payload_json FROM security_outbox"))
    assert "$argon2$secreto" not in texto and "intentos_fallidos" not in texto
    assert conn.execute("SELECT security_baseline_at FROM replication_stations WHERE id=?",
                        (ESTACION,)).fetchone()[0] == T0.isoformat()

    assert SecurityBaselineUseCase().run(conn, ESTACION, now=T0) == 0
    assert len(_outbox(conn)) == escritas


def test_the_station_cycle_runs_the_baseline_once(conn):
    def fabrica(_conn):
        return (StationTransportConfig(ESTACION, SUCURSAL, "https://central.example"),
                MissingReplicationTransport("sin servidor en la prueba"))

    run_station_replication(conn, transport_factory=fabrica, now=T0)
    primeras = conn.execute("SELECT COUNT(*) FROM security_outbox").fetchone()[0]
    assert primeras > 0
    run_station_replication(conn, transport_factory=fabrica, now=T0)
    assert conn.execute("SELECT COUNT(*) FROM security_outbox").fetchone()[0] == primeras
    # Quedaron preparadas para subir (la fuente de seguridad del motor único).
    assert conn.execute("SELECT COUNT(*) FROM replication_envelopes WHERE source='security'"
                        ).fetchone()[0] == primeras


def test_an_unknown_station_is_an_error(conn):
    with pytest.raises(LookupError):
        SecurityBaselineUseCase().run(conn, ESTACION, now=T0)
