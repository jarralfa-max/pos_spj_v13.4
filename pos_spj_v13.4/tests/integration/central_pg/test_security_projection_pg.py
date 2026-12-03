"""Réplica central de seguridad contra PostgreSQL REAL (SDLC-SYNC-006, criterio 11;
CI `central-postgres`).

* p008 es aditiva e idempotente (una segunda corrida no ejecuta nada) y su
  reversa `p008_down` deja el esquema como en p007 sin perder los hechos.
* La proyección abre versiones con vigencia sin traslape (la exclusión de p008),
  repite la batería del puerto en memoria (un hecho dos veces, SUPERSEDED,
  DEPENDENCY_MISSING, SECURITY_CONCURRENT_CHANGE con la versión restrictiva,
  SECURITY_IDENTITY_COLLISION) y la consulta en un instante lee esas versiones.
* Un inventario inicial desde una estación POS se acepta sólo la primera vez.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

psycopg = pytest.importorskip("psycopg")
DSN = os.environ.get("SPJ_TEST_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="sin PostgreSQL de prueba (SPJ_TEST_PG_DSN)")

import migrations.engine as engine  # noqa: E402
from backend.infrastructure.db.database import (  # noqa: E402
    DatabaseSettings,
    create_connection_factory,
)
from backend.shared.ids import new_uuid  # noqa: E402

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def pg():
    nombre = f"t_{uuid.uuid4().hex[:12]}"
    base = create_connection_factory(DatabaseSettings.postgresql(DSN))
    c = base()
    with c.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {nombre}")
        cur.execute(f"SET search_path TO {nombre}")
    c.commit()
    engine.up_postgresql(c)
    yield c
    c.rollback()
    with c.cursor() as cur:
        cur.execute(f"DROP SCHEMA {nombre} CASCADE")
    c.commit()
    c.close()


class _Estacion:
    def __init__(self, pg, tipo="ADMIN"):
        from backend.application.sync.central_ingestion import CentralIngestionService
        from backend.application.sync.station_admin import CentralStationAdmin
        from backend.infrastructure.central.sync_inbox_repository import (
            PostgresCentralInboxRepository,
        )
        self.repo = PostgresCentralInboxRepository(pg)
        self.emitida = CentralStationAdmin(self.repo).register(
            station_id=new_uuid(), branch_id=new_uuid(), workstation_type=tipo)
        self.servicio = CentralIngestionService(self.repo)
        self.seq = 0
        self.versiones: dict[str, int] = {}

    def enviar(self, foto, *, base=None, at=T0, baseline_run=None, version=None):
        from backend.shared.sync.replication_envelope import ReplicationEnvelope

        tipo = {"USER": "user", "ROLE": "role", "ROLE_ASSIGNMENT": "role_assignment"}[foto.kind]
        evento = {"USER": "SECURITY_USER_SNAPSHOT", "ROLE": "SECURITY_ROLE_SNAPSHOT",
                  "ROLE_ASSIGNMENT": "SECURITY_ROLE_ASSIGNMENT_SNAPSHOT"}[foto.kind]
        self.seq += 1
        if version is None:
            version = self.versiones.get(foto.aggregate_id, 0) + 1
        self.versiones[foto.aggregate_id] = max(version, self.versiones.get(foto.aggregate_id, 0))
        sobre = ReplicationEnvelope(
            event_id=new_uuid(), operation_id=new_uuid(), event_type=evento, schema_version=1,
            aggregate_type=f"security.{tipo}", aggregate_id=foto.aggregate_id,
            aggregate_version=version, branch_id=self.emitida.branch_id,
            workstation_id=self.emitida.station_id, sequence_no=self.seq, occurred_at=at,
            actor_id=new_uuid(),
            payload={"snapshot": foto.to_dict(), "base_event_id": base,
                     "changed_at": at.isoformat(), "baseline": baseline_run is not None,
                     "baseline_run_id": baseline_run}).to_dict()
        acuse = self.servicio.ingest(self.repo.get_station(self.emitida.station_id), [sobre],
                                     now=at).acks[0]
        return sobre["event_id"], acuse


def _proyectar(pg):
    from backend.application.sync.central_projection import CentralProjector
    from backend.infrastructure.central.projection_repository import (
        PostgresCentralProjectionRepository,
    )
    return CentralProjector(PostgresCentralProjectionRepository(pg)).run_once()


def _versiones(pg, kind, agg):
    from backend.infrastructure.central.projection_repository import (
        PostgresCentralProjectionRepository,
    )
    return PostgresCentralProjectionRepository(pg).security_versions(kind, agg)


def _conflictos(pg, kind):
    with pg.cursor() as cur:
        cur.execute("SELECT count(*) FROM sync_conflicts WHERE kind = %s", (kind,))
        return cur.fetchone()[0]


def _fotos():
    from backend.domain.security.replication_snapshot import (
        RoleAssignmentSnapshot,
        RoleSnapshot,
        UserSecuritySnapshot,
    )
    rol_id, user_id, sucursal = new_uuid(), new_uuid(), new_uuid()

    def rol(codes, **kw):
        return RoleSnapshot(role_id=kw.get("role_id", rol_id), name=kw.get("name", "supervisor"),
                            active=True, granted_codes=frozenset(codes))

    def usuario(**kw):
        return UserSecuritySnapshot(
            user_id=kw.get("user_id", user_id), username=kw.get("username", "ana"), name="Ana",
            role_id=rol_id, home_branch_id=sucursal, assigned_branch_ids=frozenset(),
            active=kw.get("active", True), user_overrides=kw.get("user_overrides", ()))

    def asignacion(**kw):
        return RoleAssignmentSnapshot(
            assignment_id=kw.get("assignment_id", new_uuid()), user_id=user_id, role_id=rol_id,
            scope_type="COMPANY", scope_id=new_uuid(), valid_from=None, valid_until=None,
            status=kw.get("status", "ACTIVE"), reason="x")

    return rol, usuario, asignacion, rol_id, user_id, sucursal


# ── migración ──────────────────────────────────────────────────────────────
def test_p008_is_additive_idempotent_and_reversible(pg):
    assert engine.up_postgresql(pg) == 0
    with pg.cursor() as cur:
        cur.execute("SELECT count(*) FROM schema_migrations WHERE version = 'p008'")
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT column_name FROM information_schema.columns"
                    " WHERE table_schema = current_schema() AND table_name = 'sync_stations'"
                    " AND column_name = 'security_baseline_run_id'")
        assert cur.fetchone() is not None
    from migrations.pg.p008_central_security import p008_down
    p008_down(pg)
    pg.commit()
    with pg.cursor() as cur:
        cur.execute("SELECT to_regclass('central_security_versions')")
        assert cur.fetchone()[0] is None
    assert engine.up_postgresql(pg) == 1     # vuelve a aplicarse sobre p001…p007


# ── proyección ─────────────────────────────────────────────────────────────
def test_versions_never_overlap_and_keep_history(pg):
    rol, _usuario, asignacion, rol_id, _u, _s = _fotos()
    a = _Estacion(pg)
    uno, _ = a.enviar(rol({"POS.ver"}))
    a.enviar(rol(set()), base=uno, at=T0 + timedelta(hours=1))
    # Un hecho que no abre versión (su usuario no existe): su event_id sirve para
    # probar la exclusión sin chocar antes con UNIQUE (event_id).
    libre, _ = a.enviar(asignacion())
    pg.commit()
    _proyectar(pg)
    v1, v2 = _versiones(pg, "ROLE", rol_id)
    assert v1["effective_to"] == v2["effective_from"] == T0 + timedelta(hours=1)
    assert v2["effective_to"] is None
    with pg.cursor() as cur, pytest.raises(psycopg.errors.ExclusionViolation):
        cur.execute("INSERT INTO central_security_versions (id, kind, aggregate_id, version,"
                    " effective_from, snapshot, event_id, source_station_id)"
                    " VALUES (%s, 'ROLE', %s, 9, %s, '{}'::jsonb, %s, %s)",
                    (new_uuid(), rol_id, T0 + timedelta(minutes=30), libre,
                     a.emitida.station_id))
    pg.rollback()


def test_the_memory_battery_holds_on_postgresql(pg):
    rol, usuario, asignacion, rol_id, user_id, _s = _fotos()
    a, b = _Estacion(pg), _Estacion(pg)
    # DEPENDENCY_MISSING: la asignación llega antes que su usuario y su rol.
    pendiente = asignacion()
    a.enviar(pendiente)
    pg.commit()
    _proyectar(pg)
    assert _versiones(pg, "ROLE_ASSIGNMENT", pendiente.assignment_id) == []
    # Rol desde A; B cambia sin haberlo visto → conflicto y versión restrictiva.
    a.enviar(rol({"POS.ver", "CAJA.ver"}))
    b.enviar(rol({"CAJA.ver"}), at=T0 + timedelta(minutes=1))
    a.enviar(usuario())
    # Una foto más vieja de la misma estación: aquí ya la detiene la ingesta
    # (AGGREGATE_VERSION_REGRESSION) y nunca llega a proyectarse; SUPERSEDED en la
    # proyección lo cubre la batería en memoria.
    _, regresion = a.enviar(usuario(active=False), version=1, at=T0 + timedelta(minutes=2))
    assert regresion.error_code == "AGGREGATE_VERSION_REGRESSION"
    # Colisión de identidad: mismo usuario «ana» con otro id desde B.
    b.enviar(usuario(user_id=new_uuid()))
    pg.commit()
    _proyectar(pg)
    _proyectar(pg)   # la asignación se reintenta sola
    vigente = _versiones(pg, "ROLE", rol_id)[-1]
    assert vigente["restrictive"] is True
    assert vigente["snapshot"]["granted_codes"] == ["CAJA.ver"]
    assert _conflictos(pg, "SECURITY_CONCURRENT_CHANGE") == 1
    assert _conflictos(pg, "SECURITY_IDENTITY_COLLISION") == 1
    assert len(_versiones(pg, "USER", user_id)) == 1
    assert len(_versiones(pg, "ROLE_ASSIGNMENT", pendiente.assignment_id)) == 1
    # Reproyectar no duplica nada.
    _proyectar(pg)
    assert len(_versiones(pg, "ROLE", rol_id)) == 2


def test_point_in_time_query_reads_postgresql_versions(pg):
    from backend.application.sync.central_permission_query import CentralPermissionQuery
    from backend.infrastructure.central.security_permission_repository import (
        PostgresSecurityVersionReader,
    )
    rol, usuario, _asig, rol_id, user_id, sucursal = _fotos()
    a = _Estacion(pg)
    uno, _ = a.enviar(rol({"POS.ver"}))
    a.enviar(usuario())
    a.enviar(rol(set()), base=uno, at=T0 + timedelta(hours=1))
    pg.commit()
    _proyectar(pg)
    consulta = CentralPermissionQuery(PostgresSecurityVersionReader(pg))
    antes = consulta.has_permission(user_id, "POS.ver", sucursal,
                                    T0 + timedelta(hours=1) - timedelta(seconds=1))
    despues = consulta.has_permission(user_id, "POS.ver", sucursal,
                                      T0 + timedelta(hours=1, seconds=1))
    assert (antes.status, despues.status) == ("GRANTED", "DENIED")
    assert consulta.has_permission(new_uuid(), "POS.ver", sucursal, T0).status == "UNKNOWN"


def test_a_pos_baseline_is_accepted_once(pg):
    rol, *_ = _fotos()
    caja = _Estacion(pg, tipo="POS")
    primera = new_uuid()
    _, acuse = caja.enviar(rol(set()), baseline_run=primera)
    assert acuse.outcome.value == "ACCEPTED"
    assert caja.repo.security_baseline_run(caja.emitida.station_id) == primera
    _, otra = caja.enviar(rol(set()), baseline_run=new_uuid())
    assert (otra.outcome.value, otra.error_code) == ("CONFLICT", "CAPABILITY_NOT_ALLOWED")
