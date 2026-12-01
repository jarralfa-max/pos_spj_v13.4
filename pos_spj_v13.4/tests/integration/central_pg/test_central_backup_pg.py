"""Respaldo → restauración del PostgreSQL central sobre un PostgreSQL REAL
(SDLC-ARQ-HYB-003; ADR-007). Corre sólo con `SPJ_TEST_PG_DSN` (job `central-postgres`).

Crea dos bases temporales: una de origen con el esquema del carril PostgreSQL y un
hecho, y otra vacía donde se restaura el respaldo. Al final se borran las dos.
"""

from __future__ import annotations

import os
import shutil
import uuid
from urllib.parse import urlsplit, urlunsplit

import pytest

psycopg = pytest.importorskip("psycopg")
DSN = os.environ.get("SPJ_TEST_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="sin PostgreSQL de prueba (SPJ_TEST_PG_DSN)")

import migrations.engine as engine  # noqa: E402
from backend.infrastructure.central.health import probe_central_database  # noqa: E402
from backend.infrastructure.central.postgres_backup import PostgresBackup  # noqa: E402
from backend.infrastructure.db.database import (  # noqa: E402
    DatabaseSettings,
    create_connection_factory,
)
from backend.shared.ids import new_uuid  # noqa: E402


def _dsn_de(base: str) -> str:
    partes = urlsplit(DSN)
    return urlunsplit((partes.scheme, partes.netloc, f"/{base}", partes.query, partes.fragment))


@pytest.fixture
def bases():
    nombres = [f"spj_bk_{uuid.uuid4().hex[:10]}" for _ in range(2)]
    admin = psycopg.connect(DSN, autocommit=True)
    for nombre in nombres:
        admin.execute(f"CREATE DATABASE {nombre}")
    yield [_dsn_de(n) for n in nombres]
    for nombre in nombres:
        admin.execute(f"DROP DATABASE IF EXISTS {nombre} WITH (FORCE)")
    admin.close()


def test_backup_and_restore_round_trip(bases, tmp_path):
    assert shutil.which("pg_dump") and shutil.which("pg_restore"), \
        "El job central-postgres instala postgresql-client"
    origen, destino = bases
    fabrica = create_connection_factory(DatabaseSettings.postgresql(origen))
    conn = fabrica()
    engine.up_postgresql(conn)
    estacion = new_uuid()
    with conn.cursor() as cur:
        cur.execute("INSERT INTO sync_stations (id, branch_id, credential_hash)"
                    " VALUES (%s, %s, 'huella')", (estacion, new_uuid()))
    conn.commit()
    conn.close()
    assert probe_central_database(fabrica)[0] is True

    respaldo = PostgresBackup(origen)
    archivo = respaldo.backup(tmp_path)
    assert archivo.stat().st_size > 0
    respaldo.restore(archivo, target_dsn=destino)

    restaurada = create_connection_factory(DatabaseSettings.postgresql(destino))
    sano, cuerpo = probe_central_database(restaurada)
    assert sano is True and cuerpo["schema"]["pending"] == []
    conn = restaurada()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM sync_stations WHERE id = %s", (estacion,))
            assert cur.fetchone()[0] == 1
    finally:
        conn.close()


def test_health_degrades_when_a_migration_is_missing(bases):
    origen, _ = bases
    fabrica = create_connection_factory(DatabaseSettings.postgresql(origen))
    assert probe_central_database(fabrica)[1]["status"] == "degraded"
