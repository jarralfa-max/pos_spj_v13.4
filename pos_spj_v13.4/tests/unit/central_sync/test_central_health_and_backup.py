"""SDLC-ARQ-HYB-003 — salud real, respaldo y artefactos de despliegue del central.

Antes `/health` respondía «ok» sin tocar la base, no había `pg_dump`/restauración
ni artefactos de despliegue (el docstring citaba Caddy y systemd que no existían).

Sin PostgreSQL: la salud usa una conexión simulada; el respaldo se prueba hasta la
línea de comandos (sin contraseñas en ella). El ida y vuelta real
`pg_dump` → `pg_restore` corre en CI (`tests/integration/central_pg/test_central_backup_pg.py`).
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.central_app import CentralSyncWorkflow, create_central_app
from backend.infrastructure.central.health import probe_central_database
from backend.infrastructure.central.postgres_backup import (
    PostgresBackup,
    split_dsn_secret,
)
from migrations.engine import PG_MIGRATIONS

RAIZ = Path(__file__).resolve().parents[3]
DESPLIEGUE = RAIZ / "deploy" / "central"


class _Cursor:
    def __init__(self, conn):
        self._conn = conn
        self._filas = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        if "schema_migrations" in sql:
            if self._conn.sin_tabla:
                raise RuntimeError('relation "schema_migrations" does not exist')
            self._filas = [(v,) for v in self._conn.versiones]
        else:
            self._filas = [(1,)]

    def fetchone(self):
        return self._filas[0] if self._filas else None

    def fetchall(self):
        return list(self._filas)


class _Conexion:
    def __init__(self, versiones=(), sin_tabla=False):
        self.versiones, self.sin_tabla, self.cerrada = list(versiones), sin_tabla, False

    def cursor(self):
        return _Cursor(self)

    def rollback(self):
        pass

    def close(self):
        self.cerrada = True


def _todas():
    return [m.version for m in PG_MIGRATIONS]


def _cae():
    raise OSError("connection refused: postgresql://spj:secreto@db/spj")


# ── salud ───────────────────────────────────────────────────────────────────
def test_probe_ok_when_database_answers_and_schema_is_current():
    conexion = _Conexion(_todas())
    sano, cuerpo = probe_central_database(lambda: conexion)
    assert sano is True and conexion.cerrada
    assert cuerpo["database"] == "ok"
    assert cuerpo["schema"] == {"expected": _todas()[-1], "applied": _todas()[-1],
                                "pending": []}


def test_probe_reports_pending_migrations():
    sano, cuerpo = probe_central_database(lambda: _Conexion(_todas()[:-1]))
    assert sano is False and cuerpo["status"] == "degraded"
    assert cuerpo["schema"]["pending"] == [_todas()[-1]]
    sano, cuerpo = probe_central_database(lambda: _Conexion(sin_tabla=True))
    assert sano is False and cuerpo["schema"]["pending"] == _todas()


def test_probe_never_leaks_the_connection_error():
    sano, cuerpo = probe_central_database(_cae)
    assert sano is False and cuerpo == {"status": "error", "database": "unreachable"}


def test_health_endpoint_checks_the_database():
    flujo = CentralSyncWorkflow(_cae, lambda c: None)
    cliente = TestClient(create_central_app(flujo))
    respuesta = cliente.get("/health")
    assert respuesta.status_code == 503
    assert respuesta.json()["database"] == "unreachable"
    assert "secreto" not in respuesta.text

    sano = CentralSyncWorkflow(lambda: _Conexion(_todas()), lambda c: None)
    respuesta = TestClient(create_central_app(sano)).get("/health")
    assert respuesta.status_code == 200
    assert respuesta.json()["status"] == "ok" and respuesta.json()["api_version"]


def test_unconfigured_central_is_not_healthy():
    respuesta = TestClient(create_central_app(None)).get("/health")
    assert respuesta.status_code == 503 and respuesta.json() == {"status": "unconfigured"}


# ── respaldo ────────────────────────────────────────────────────────────────
def test_the_password_never_travels_on_the_command_line(tmp_path):
    dsn = "postgresql://spj:s3cr3t%21@db.local:5432/spj_central?sslmode=require"
    sin_secreto, clave = split_dsn_secret(dsn)
    assert clave == "s3cr3t!" and "s3cr3t" not in sin_secreto
    llamadas = []

    def correr(argv, env):
        llamadas.append((argv, env))
        Path(argv[argv.index("--file") + 1]).write_bytes(b"PGDMP")

    respaldo = PostgresBackup(dsn, runner=correr)
    archivo = respaldo.backup(tmp_path, stamp="20261201T030000Z")
    argv, env = llamadas[0]
    assert argv[0] == "pg_dump" and "--format=custom" in argv
    assert all("s3cr3t" not in parte for parte in argv)
    assert env["PGPASSWORD"] == "s3cr3t!"
    assert archivo.name == "spj_central-20261201T030000Z.dump"


def test_restore_targets_an_explicit_database_and_checks_the_archive(tmp_path):
    llamadas = []
    respaldo = PostgresBackup("postgresql://spj@db/spj_central",
                              runner=lambda argv, env: llamadas.append(argv))
    archivo = tmp_path / "spj_central-x.dump"
    archivo.write_bytes(b"PGDMP")
    respaldo.restore(archivo, target_dsn="postgresql://spj@db/spj_restaurada")
    lista, restaura = llamadas
    assert lista[:2] == ["pg_restore", "--list"]
    assert restaura[0] == "pg_restore" and "--exit-on-error" in restaura
    assert any("spj_restaurada" in parte for parte in restaura)


def test_retention_keeps_the_newest_backups(tmp_path):
    for dia in range(1, 6):
        (tmp_path / f"spj_central-2026120{dia}T030000Z.dump").write_bytes(b"PGDMP")
    (tmp_path / "otra-cosa.txt").write_text("x")
    borrados = PostgresBackup("postgresql://spj@db/spj_central").prune(tmp_path, keep=2)
    assert len(borrados) == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "otra-cosa.txt", "spj_central-20261204T030000Z.dump",
        "spj_central-20261205T030000Z.dump"]


# ── artefactos de despliegue ────────────────────────────────────────────────
def test_deployment_artifacts_exist_and_hold_no_secrets():
    caddy = (DESPLIEGUE / "Caddyfile").read_text(encoding="utf-8")
    servicio = (DESPLIEGUE / "spj-central.service").read_text(encoding="utf-8")
    respaldo = (DESPLIEGUE / "spj-central-backup.service").read_text(encoding="utf-8")
    temporizador = (DESPLIEGUE / "spj-central-backup.timer").read_text(encoding="utf-8")
    ejemplo = (DESPLIEGUE / "central.env.example").read_text(encoding="utf-8")
    assert "reverse_proxy 127.0.0.1:8100" in caddy
    assert "--host 127.0.0.1 --port 8100" in servicio
    assert "EnvironmentFile=/etc/spj/central.env" in servicio
    assert "EnvironmentFile=/etc/spj/central.env" in respaldo
    assert "scripts/central_backup.py" in respaldo and "OnCalendar=" in temporizador
    for texto in (caddy, servicio, respaldo, temporizador, ejemplo):
        assert "postgresql://" not in texto.replace("postgresql://USUARIO:CLAVE@", "")
    assert "SPJ_PG_DSN=postgresql://USUARIO:CLAVE@" in ejemplo
    assert not any(n == "central.env" for n in os.listdir(DESPLIEGUE))
