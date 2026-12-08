"""SDLC-SEC-005 — nonces compartidos sobre un PostgreSQL REAL (p009).

Corre sólo si existe `SPJ_TEST_PG_DSN` (trabajo `central-postgres` del CI).
Dos almacenes con conexiones distintas (dos réplicas de la API) no aceptan el
mismo nonce; p009 es idempotente y reversible.
"""

from __future__ import annotations

import os
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
DSN = os.environ.get("SPJ_TEST_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="sin PostgreSQL de prueba (SPJ_TEST_PG_DSN)")

import migrations.engine as engine  # noqa: E402
from backend.infrastructure.db.database import (  # noqa: E402
    DatabaseSettings,
    create_connection_factory,
)

T0 = 1_790_000_000.0


@pytest.fixture
def fabrica():
    nombre = f"t_{uuid.uuid4().hex[:12]}"
    base = create_connection_factory(DatabaseSettings.postgresql(DSN))

    def conectar():
        c = base()
        with c.cursor() as cur:
            cur.execute(f"SET search_path TO {nombre}")
        c.commit()
        return c

    c = base()
    with c.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {nombre}")
        cur.execute(f"SET search_path TO {nombre}")
    c.commit()
    engine.up_postgresql(c)
    yield conectar
    with c.cursor() as cur:
        cur.execute(f"DROP SCHEMA {nombre} CASCADE")
    c.commit()
    c.close()


def test_two_replicas_never_accept_the_same_nonce(fabrica):
    from backend.infrastructure.central.nonce_store import PostgresNonceStore

    assert PostgresNonceStore(fabrica).add("e:n", T0) is True
    assert PostgresNonceStore(fabrica).add("e:n", T0 + 1) is False
    assert PostgresNonceStore(fabrica).add("e:otro", T0 + 1) is True


def test_p009_is_idempotent_and_reversible(fabrica):
    from migrations.pg.p009_central_device_nonces import p009_down

    c = fabrica()
    assert engine.up_postgresql(c) == 0
    p009_down(c)
    c.commit()
    with c.cursor() as cur:
        cur.execute("SELECT to_regclass('central_device_nonces')")
        assert cur.fetchone()[0] is None
    assert engine.up_postgresql(c) == 1
    c.close()
