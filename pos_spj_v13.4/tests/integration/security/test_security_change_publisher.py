"""`SecurityChangePublisher` (SDLC-SYNC-006, criterios 1 y 3) sobre una base
temporal migrada con el motor oficial.

Fija: la foto de cada agregado sale del estado real; `base_event_id` encadena
las fotos de un mismo agregado (DV3); el publicador no confirma (la foto se va
con la transacción del cambio); un id no UUIDv7 queda en `LEGACY_USER_ID`; y
ningún payload trae contraseñas ni bloqueos.
"""

from __future__ import annotations

import json
import shutil
import sqlite3

import pytest

from backend.application.security.security_change_publisher import (
    LEGACY_USER_ID,
    SecurityChangePublisher,
)
from backend.domain.security.replication_snapshot import FORBIDDEN_FIELDS
from backend.shared.ids import SYSTEM_ROLE_UUIDS, new_uuid
from tests.integration._born_clean_db import make_db

CAJERO = SYSTEM_ROLE_UUIDS["cajero"]
BRANCH = "01900000-0000-7000-8000-000000000001"


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    from migrations.engine import up

    path = tmp_path_factory.mktemp("publisher") / "plantilla.sqlite"
    conn = sqlite3.connect(path)
    up(conn)
    conn.close()
    return path


@pytest.fixture
def conn(template, tmp_path):
    copia = tmp_path / "erp.sqlite"
    shutil.copyfile(template, copia)
    c = sqlite3.connect(copia)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def _user(conn, *, user_id=None, rol="cajero") -> str:
    uid = user_id or new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo, intentos_fallidos, bloqueado_hasta, locked_reason)"
                 " VALUES (?,?,?,?,?,?,1,3,'2099-01-01','PASSWORD')",
                 (uid, "Ana", f"ana-{uid[-4:]}", "$argon2$secreto", rol, BRANCH))
    return uid


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM security_outbox ORDER BY rowid")]


def _payload(fila):
    return json.loads(fila["payload_json"])


def test_user_snapshot_comes_from_the_real_state(conn):
    uid = _user(conn)
    otra = new_uuid()
    conn.execute("INSERT INTO usuarios_sucursales (usuario_id, sucursal_id) VALUES (?,?)",
                 (uid, otra))
    conn.execute("INSERT INTO usuario_permisos (id, usuario_id, modulo, accion, permitido)"
                 " VALUES (?,?,?,?,0)", (new_uuid(), uid, "POS", "ver"))
    conn.execute("INSERT INTO usuario_sucursal_permisos (id, usuario_id, sucursal_id, modulo,"
                 " accion, permitido) VALUES (?,?,?,?,?,1)",
                 (new_uuid(), uid, otra, "POS", "ver"))
    actor, op = new_uuid(), new_uuid()
    event_id = SecurityChangePublisher(conn).publish_user(uid, actor=actor, operation_id=op)

    [fila] = _rows(conn)
    assert (fila["event_name"], fila["aggregate_type"], fila["entity_id"], fila["status"],
            fila["operation_id"]) == ("SECURITY_USER_SNAPSHOT", "user", uid, "PENDING", op)
    sobre = _payload(fila)
    assert (sobre["event_id"], sobre["entity_id"], sobre["user_id"]) == (event_id, uid, actor)
    assert sobre["payload"]["snapshot"] == {
        "user_id": uid, "username": f"ana-{uid[-4:]}", "name": "Ana", "role_id": CAJERO,
        "home_branch_id": BRANCH, "assigned_branch_ids": [otra], "active": True,
        "user_overrides": [{"code": "POS.ver", "granted": False}],
        "branch_overrides": [{"branch_id": otra, "code": "POS.ver", "granted": True}]}
    assert sobre["payload"]["baseline"] is False
    assert sobre["payload"]["base_event_id"] is None


def test_role_and_assignment_snapshots(conn):
    publicador = SecurityChangePublisher(conn)
    publicador.publish_role(CAJERO)
    foto = _payload(_rows(conn)[0])["payload"]["snapshot"]
    esperados = {f"{m}.{a}" for m, a in conn.execute(
        "SELECT modulo, accion FROM rol_permisos WHERE rol_id=? AND permitido=1", (CAJERO,))}
    assert foto["name"] == "cajero" and set(foto["granted_codes"]) == esperados

    uid = _user(conn)
    aid = new_uuid()
    conn.execute("INSERT INTO user_role_assignments (id, user_id, role_id, scope_type, scope_id,"
                 " status, reason, created_at) VALUES (?,?,?,?,?,'ACTIVE','cubre','2026-01-01')",
                 (aid, uid, SYSTEM_ROLE_UUIDS["gerente"], "ORG_UNIT", BRANCH))
    publicador.publish_assignment(aid)
    fila = _rows(conn)[-1]
    assert (fila["event_name"], fila["aggregate_type"]) == (
        "SECURITY_ROLE_ASSIGNMENT_SNAPSHOT", "role_assignment")
    foto = _payload(fila)["payload"]["snapshot"]
    assert (foto["assignment_id"], foto["user_id"], foto["scope_type"], foto["status"]) == (
        aid, uid, "ORG_UNIT", "ACTIVE")


def test_base_event_id_chains_the_snapshots_of_one_aggregate(conn):
    uid = _user(conn)
    publicador = SecurityChangePublisher(conn)
    primero = publicador.publish_user(uid)
    publicador.publish_role(CAJERO)          # otro agregado: no entra en la cadena
    segundo = publicador.publish_user(uid)
    publicador.publish_user(uid)
    bases = [_payload(f)["payload"]["base_event_id"] for f in _rows(conn)
             if f["aggregate_type"] == "user"]
    assert bases == [None, primero, segundo]


def test_the_publisher_never_commits(conn):
    uid = _user(conn)
    conn.commit()
    SecurityChangePublisher(conn).publish_user(uid)
    assert conn.in_transaction
    conn.rollback()
    assert _rows(conn) == []


def test_no_payload_carries_passwords_or_lockouts(conn):
    uid = _user(conn)
    SecurityChangePublisher(conn).publish_user(uid)
    texto = _rows(conn)[0]["payload_json"]
    for campo in FORBIDDEN_FIELDS:
        assert campo not in texto
    assert "$argon2$secreto" not in texto and "2099-01-01" not in texto


def test_a_legacy_user_id_stays_local(conn):
    _user(conn, user_id="7")
    SecurityChangePublisher(conn).publish_user("7")
    assert _rows(conn)[0]["status"] == LEGACY_USER_ID


def test_before_migration_485_nothing_is_published():
    c = make_db()
    assert SecurityChangePublisher(c).publish_role(CAJERO) is None
