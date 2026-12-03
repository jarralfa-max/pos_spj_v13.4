"""Criterio 4 de SDLC-SYNC-006: el motor único de replicación toma
`security_outbox` y lo sube con el sobre canónico.

Base temporal migrada con el motor oficial y un transporte en memoria. Un id
legacy (no UUIDv7) se queda en la estación.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from backend.application.security.security_change_publisher import SecurityChangePublisher
from backend.application.sync.replication_outbox import ReplicationOutboxService
from backend.shared.ids import SYSTEM_ROLE_UUIDS, new_uuid
from backend.shared.sync.replication_envelope import ReplicationAck, ReplicationOutcome

ESTACION = "01900000-0000-7000-8000-00000000e001"
SUCURSAL = "01900000-0000-7000-8000-000000000001"
T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


class _Transporte:
    configured = True

    def __init__(self):
        self.sobres = []

    def push(self, *, station_id, branch_id, envelopes):
        self.sobres.extend(envelopes)
        return [ReplicationAck(event_id=s.event_id, outcome=ReplicationOutcome.ACCEPTED)
                for s in envelopes]


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    from migrations.engine import up

    c = sqlite3.connect(tmp_path_factory.mktemp("sec_source") / "erp.sqlite")
    c.row_factory = sqlite3.Row
    up(c)
    ReplicationOutboxService.register_station(c, station_id=ESTACION, branch_id=SUCURSAL,
                                              now=T0)
    yield c
    c.close()


def test_security_outbox_is_replicated_with_a_canonical_envelope(conn):
    uid = new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES (?,?,?,?,?,?,1)", (uid, "Ana", "ana", "secreto", "cajero",
                                                     SUCURSAL))
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES ('42','Legacy','legacy','x','cajero',?,1)", (SUCURSAL,))
    actor = new_uuid()
    publicador = SecurityChangePublisher(conn)
    rol_evento = publicador.publish_role(SYSTEM_ROLE_UUIDS["cajero"], actor=actor)
    usuario_evento = publicador.publish_user(uid, actor=actor)
    publicador.publish_user("42", actor=actor)
    conn.commit()

    transporte = _Transporte()
    resultado = ReplicationOutboxService(transporte).synchronize(
        conn, station_id=ESTACION, now=T0)
    seguridad = [s for s in transporte.sobres if s.aggregate_type.startswith("security.")]

    assert [(s.event_id, s.event_type, s.aggregate_type, s.aggregate_id) for s in seguridad] == [
        (rol_evento, "SECURITY_ROLE_SNAPSHOT", "security.role", SYSTEM_ROLE_UUIDS["cajero"]),
        (usuario_evento, "SECURITY_USER_SNAPSHOT", "security.user", uid)]
    sobre = seguridad[1]
    assert (sobre.actor_id, sobre.branch_id, sobre.aggregate_version) == (actor, SUCURSAL, 1)
    assert sobre.payload["snapshot"]["user_id"] == uid
    assert "password_hash" not in sobre.to_json()
    assert resultado.synced >= 2

    # El usuario legacy no se sube: sigue en su outbox, sin sobre.
    assert conn.execute("SELECT status FROM security_outbox WHERE entity_id='42'"
                        ).fetchone()[0] == "LEGACY_USER_ID"
    assert conn.execute("SELECT COUNT(*) FROM replication_envelopes WHERE source='security'"
                        ).fetchone()[0] == 2
