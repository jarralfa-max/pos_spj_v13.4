"""SDLC-SYNC-005 — transporte configurado, ciclo periódico y contabilidad de intentos.

Antes `cash_register_factory` caía siempre a `MissingReplicationTransport` (nadie
asignaba el transporte), no había ciclo periódico y cada «Sincronizar» manual sumaba
un intento: tras `MAX_ATTEMPTS` todos los sobres pasaban a MUERTO sin haber salido
nunca de la estación.

Ahora:
* sin transporte configurado el ciclo prepara (la cola es visible) pero no toma
  sobres: no consume intentos;
* un `TransportUnavailable` (red caída, central ocupado, credencial rechazada) deja
  el lote en reintento sin contarlo: una caída larga no mata la cola;
* el transporte sale de la vinculación del equipo (`device_enrollment`) y de su
  llave privada en el almacén de secretos del sistema — nada en código;
* el shell corre el ciclo periódico (`sync.replication`).

Central: transporte de prueba (sin red). El recorrido HTTP real contra la API está
en `tests/integration/central_sync/test_sync_api_end_to_end.py`.
"""

from __future__ import annotations

import importlib
import inspect
import random
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend.application.sync.replication_outbox import (
    MAX_ATTEMPTS,
    MissingReplicationTransport,
    ReplicationOutboxService,
    TransportUnavailable,
)
from backend.domain.cash_register.events import CashEvents, cash_event_payload
from backend.infrastructure.db.repositories.cash_register.unit_of_work import (
    CashRegisterUnitOfWork,
)
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
from backend.infrastructure.sync.http_transport import HttpReplicationTransport
from backend.infrastructure.sync.station_transport import (
    build_station_transport,
    device_key_secret_name,
    run_station_replication,
)
from backend.shared.ids import new_uuid
from backend.shared.security.device_signature import generate_device_keypair
from backend.shared.sync.replication_envelope import ReplicationAck

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def db():
    c = sqlite3.connect(":memory:")
    importlib.import_module(
        "migrations.standalone.175_cash_register_bounded_context_schema").run(c)
    create_inventory_schema(c)
    importlib.import_module("migrations.standalone.350_replication_engine").run(c)
    c.commit()
    yield c
    c.close()


def _caja(db, sucursal):
    evento = cash_event_payload(CashEvents.HARDWARE_DIAGNOSED, operation_id=new_uuid(),
                                entity_id=new_uuid(), branch_id=sucursal, user_id=new_uuid())
    with CashRegisterUnitOfWork(db) as uow:
        uow.events.add(evento)
        uow.outbox.enqueue(evento)
    return evento


def _estacion(db):
    est, suc = new_uuid(), new_uuid()
    ReplicationOutboxService.register_station(db, station_id=est, branch_id=suc, now=T0)
    return est, suc


def _sobres(db):
    return db.execute("SELECT state, attempt_count, last_error FROM replication_envelopes"
                      ).fetchall()


class _Inalcanzable:
    def __init__(self):
        self.llamadas = 0

    def push(self, **_):
        self.llamadas += 1
        raise TransportUnavailable("Sin conexión con el servidor central: timeout")


class _Acepta:
    def __init__(self):
        self.lotes = []

    def push(self, *, station_id, branch_id, envelopes):
        self.lotes.append((station_id, list(envelopes)))
        return [ReplicationAck(s.event_id, "ACCEPTED", remote_revision="r1") for s in envelopes]


class _Secretos:
    def __init__(self, **valores):
        self.valores = dict(valores)

    def get_secret(self, name):
        return self.valores.get(name)


# ── contabilidad de intentos ────────────────────────────────────────────────
def test_without_transport_a_cycle_never_consumes_attempts(db):
    est, suc = _estacion(db)
    _caja(db, suc)
    motor = ReplicationOutboxService(MissingReplicationTransport(), rng=random.Random(1))
    for vuelta in range(MAX_ATTEMPTS + 5):
        resultado = motor.synchronize(db, station_id=est, now=T0 + timedelta(hours=vuelta))
    assert resultado.status == "NOT_CONFIGURED" and resultado.sent == 0
    assert _sobres(db) == [("PENDING", 0, None)]
    estado, error = db.execute("SELECT sync_status, last_error FROM replication_stations"
                               ).fetchone()
    assert estado == "ERROR" and error.startswith("TRANSPORT_NOT_CONFIGURED")


def test_a_long_outage_does_not_kill_the_queue(db):
    est, suc = _estacion(db)
    _caja(db, suc)
    caido = _Inalcanzable()
    motor = ReplicationOutboxService(caido, rng=random.Random(1))
    for vuelta in range(MAX_ATTEMPTS + 5):
        resultado = motor.synchronize(db, station_id=est, now=T0 + timedelta(hours=vuelta))
    assert caido.llamadas == MAX_ATTEMPTS + 5
    assert resultado.status == "RETRYING" and resultado.dead == 0
    [(estado, intentos, error)] = _sobres(db)
    assert (estado, intentos) == ("RETRY", 0) and error.startswith("TRANSPORT_UNAVAILABLE")
    # Vuelve la red: el mismo sobre se entrega.
    servidor = _Acepta()
    assert ReplicationOutboxService(servidor).synchronize(
        db, station_id=est, now=T0 + timedelta(days=3)).synced == 1


# ── configuración del transporte ────────────────────────────────────────────
def _vincular(db, *, estacion_id, sucursal, url="https://central.example.com",
              estado="ENROLLED"):
    importlib.import_module("migrations.standalone.354_device_enrollment").run(db)
    db.execute("INSERT INTO device_enrollment (station_id, central_url, branch_id,"
               " workstation_type, public_key, status, enrolled_at)"
               " VALUES (?,?,?,?,?,?,?)",
               (estacion_id, url, sucursal, "POS", "llave-publica", estado, T0.isoformat()))
    db.commit()


def test_no_enrollment_means_no_transport(db):
    config, transporte = build_station_transport(db, secret_store=_Secretos())
    assert config is None and isinstance(transporte, MissingReplicationTransport)
    _vincular(db, estacion_id=new_uuid(), sucursal=new_uuid(), estado="REVOKED")
    config, transporte = build_station_transport(db, secret_store=_Secretos())
    assert config is None and isinstance(transporte, MissingReplicationTransport)


def test_enrolled_station_without_its_key_stays_unconfigured(db):
    est, suc = new_uuid(), new_uuid()
    _vincular(db, estacion_id=est, sucursal=suc)
    config, transporte = build_station_transport(db, secret_store=_Secretos())
    assert config.station_id == est and config.branch_id == suc
    assert isinstance(transporte, MissingReplicationTransport)
    assert "llave" in transporte.reason


def test_enrolled_station_with_its_key_gets_the_signed_https_transport(db):
    est, suc = new_uuid(), new_uuid()
    _vincular(db, estacion_id=est, sucursal=suc)
    privada, _ = generate_device_keypair()
    config, transporte = build_station_transport(
        db, secret_store=_Secretos(**{device_key_secret_name(est): privada}))
    assert isinstance(transporte, HttpReplicationTransport)
    assert config.central_url == "https://central.example.com"


def test_a_plain_http_central_is_refused(db):
    est = new_uuid()
    _vincular(db, estacion_id=est, sucursal=new_uuid(), url="http://central.example.com")
    privada, _ = generate_device_keypair()
    _, transporte = build_station_transport(
        db, secret_store=_Secretos(**{device_key_secret_name(est): privada}))
    assert isinstance(transporte, MissingReplicationTransport)
    assert "HTTPS" in transporte.reason


# ── ciclo periódico ─────────────────────────────────────────────────────────
def test_periodic_cycle_does_nothing_until_the_station_is_enrolled(db):
    _caja(db, new_uuid())
    assert run_station_replication(db, secret_store=_Secretos()) is None
    assert db.execute("SELECT COUNT(*) FROM replication_envelopes").fetchone()[0] == 0


def test_periodic_cycle_replicates_with_the_configured_transport(db):
    est, suc = new_uuid(), new_uuid()
    _vincular(db, estacion_id=est, sucursal=suc)
    evento = _caja(db, suc)
    servidor = _Acepta()
    resultado = run_station_replication(
        db, transport_factory=lambda conn: build_station_transport(
            conn, secret_store=_Secretos())[0:1] + (servidor,), now=T0)
    assert (resultado.status, resultado.synced) == ("IDLE", 1)
    assert servidor.lotes[0][0] == est
    assert servidor.lotes[0][1][0].event_id == evento["event_id"]
    estado = ReplicationOutboxService.status(db, station_id=est)
    assert estado["sync_status"] == "IDLE" and estado["counts"]["SYNCED"] == 1


def test_the_shell_schedules_the_replication_cycle():
    from frontend.desktop.shell import desktop_shell_window_composition as shell

    fuente = inspect.getsource(shell._build_background_services)
    assert '"sync.replication"' in fuente and "_replication_tick(connection)" in fuente


def test_cash_register_composes_the_configured_transport():
    from backend.infrastructure.desktop import cash_register_factory

    fuente = inspect.getsource(cash_register_factory)
    assert "build_station_transport" in fuente
