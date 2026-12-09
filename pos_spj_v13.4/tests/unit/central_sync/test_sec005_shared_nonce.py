"""SDLC-SEC-005 — el nonce de las firmas de equipo se comparte entre procesos.

`NonceCache` vive en la memoria de UN proceso: con dos réplicas de la API (o
tras un reinicio) la misma solicitud firmada se aceptaba otra vez dentro de la
ventana de 300 s. El servidor central con PostgreSQL usa ahora un almacén en
la base (`central_device_nonces`, migración p009), compartido por todas las
réplicas.

PostgreSQL real no está en esta máquina: la base es SQLite con el mismo DDL y
el adaptador traduce `%s` → `?`. La prueba contra PostgreSQL real está en
`tests/integration/central_pg/test_central_pg_schema.py` (CI).
"""

from __future__ import annotations

import sqlite3

import pytest

from backend.shared.security.device_signature import (
    DeviceSignatureError,
    MAX_SKEW_SECONDS,
    generate_device_keypair,
    sign_request,
    verify_request,
)
from backend.shared.ids import new_uuid

T0 = 1_790_000_000.0


class _Cursor:
    def __init__(self, conn):
        self._cur = conn.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._cur.close()

    def execute(self, sql, params=()):
        self._cur.execute(sql.replace("%s", "?"), tuple(
            p.isoformat() if hasattr(p, "isoformat") else p for p in params))

    def fetchone(self):
        return self._cur.fetchone()

    @property
    def rowcount(self):
        return self._cur.rowcount


class _Conexion:
    def __init__(self, ruta):
        self._conn = sqlite3.connect(ruta)

    def cursor(self):
        return _Cursor(self._conn)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


@pytest.fixture
def fabrica(tmp_path):
    ruta = str(tmp_path / "central.db")
    from migrations.pg.p009_central_device_nonces import run

    conn = _Conexion(ruta)
    run(conn)
    conn.commit()
    conn.close()
    return lambda: _Conexion(ruta)


def test_two_api_processes_reject_the_same_signed_request(fabrica, monkeypatch):
    """Dos réplicas de la API con PostgreSQL: lo que una aceptó, la otra lo rechaza."""
    import backend.api.central_app as central_app
    import backend.infrastructure.db.database as database

    monkeypatch.setenv(database.POSTGRES_DSN_ENV, "postgresql://central")
    monkeypatch.setattr(database.DatabaseSettings, "postgresql_from_env",
                        classmethod(lambda cls: None))
    monkeypatch.setattr(database, "create_connection_factory", lambda _settings: fabrica)

    uno = central_app._from_environment()
    dos = central_app._from_environment()
    clave = f"{new_uuid()}:{new_uuid()}"

    assert uno.state.sync_workflow._nonces.add(clave, T0) is True
    assert dos.state.sync_workflow._nonces.add(clave, T0 + 1) is False
    assert dos.state.device_workflow._nonces.add(clave, T0 + 2) is False


def test_a_replayed_signature_is_rejected_by_another_store_over_the_same_base(fabrica):
    from backend.infrastructure.central.nonce_store import PostgresNonceStore

    privada, publica = generate_device_keypair()
    estacion = new_uuid()
    encabezados = sign_request(privada, method="POST", path="/api/v1/sync/events",
                               station_id=estacion, body=b"{}", now=T0)

    def verificar(store):
        return verify_request(publica, method="POST", path="/api/v1/sync/events",
                              headers=encabezados, body=b"{}", nonces=store, now=T0 + 5)

    assert verificar(PostgresNonceStore(fabrica)) == estacion
    with pytest.raises(DeviceSignatureError, match="repetida"):
        verificar(PostgresNonceStore(fabrica))


def test_nonces_older_than_the_window_are_purged(fabrica):
    from backend.infrastructure.central.nonce_store import PostgresNonceStore

    store = PostgresNonceStore(fabrica)
    assert store.add("a:1", T0) is True
    assert store.add("a:1", T0 + MAX_SKEW_SECONDS) is False
    assert store.add("b:1", T0 + MAX_SKEW_SECONDS * 2 + 1) is True

    conn = fabrica()
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM central_device_nonces WHERE nonce_key = %s", ("a:1",))
        assert cur.fetchone()[0] == 0
    conn.close()
