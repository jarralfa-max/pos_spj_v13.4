"""Proyección central de seguridad (SDLC-SYNC-006, criterios 6, 7 y 8).

Sobre el puerto EN MEMORIA (`MemorySecurityProjection`); la misma batería corre
contra PostgreSQL real en `tests/integration/central_pg/test_security_projection_pg.py`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.application.sync.central_projection import CentralProjector
from backend.domain.security.replication_snapshot import (
    RoleAssignmentSnapshot,
    RoleSnapshot,
    UserSecuritySnapshot,
)
from backend.shared.ids import SYSTEM_ROLE_UUIDS, new_uuid
from tests.unit.central_sync.memory_inbox import MemorySecurityProjection

T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
A, B = new_uuid(), new_uuid()
SUCURSAL = new_uuid()
_EVENTOS = {"USER": "SECURITY_USER_SNAPSHOT", "ROLE": "SECURITY_ROLE_SNAPSHOT",
            "ROLE_ASSIGNMENT": "SECURITY_ROLE_ASSIGNMENT_SNAPSHOT"}


def hecho(foto, *, station=A, version=1, base=None, at=T0, baseline=False):
    tipo = {"USER": "user", "ROLE": "role", "ROLE_ASSIGNMENT": "role_assignment"}[foto.kind]
    return {"event_id": new_uuid(), "event_type": _EVENTOS[foto.kind],
            "aggregate_type": f"security.{tipo}", "aggregate_id": foto.aggregate_id,
            "aggregate_version": version, "branch_id": SUCURSAL, "station_id": station,
            "occurred_at": at,
            "payload": {"snapshot": foto.to_dict(), "base_event_id": base,
                        "changed_at": at.isoformat(), "baseline": baseline,
                        "baseline_run_id": new_uuid() if baseline else None}}


def rol(codes, *, role_id=None, name="supervisor", active=True):
    return RoleSnapshot(role_id=role_id or ROL, name=name, active=active,
                        granted_codes=frozenset(codes))


def usuario(*, user_id=None, username="ana", role_id=None, active=True):
    return UserSecuritySnapshot(user_id=user_id or USUARIO, username=username, name="Ana",
                                role_id=role_id or ROL, home_branch_id=SUCURSAL,
                                assigned_branch_ids=frozenset(), active=active)


ROL, USUARIO = new_uuid(), new_uuid()


def correr(libro, *hechos, **kw):
    libro.hechos.extend(hechos)
    return CentralProjector(libro).run_once(**kw)


def versiones(libro, kind, agg):
    return libro.security_versions(kind, agg)


# ── criterio 6 ────────────────────────────────────────────────────────────
def test_the_same_fact_twice_opens_one_version():
    libro = MemorySecurityProjection()
    h = hecho(rol({"POS.ver"}))
    correr(libro, h, dict(h))
    correr(libro, retry_errors=True)
    assert len(versiones(libro, "ROLE", ROL)) == 1


def test_an_older_snapshot_from_the_same_station_is_superseded():
    libro = MemorySecurityProjection()
    nuevo = hecho(rol({"POS.ver"}), version=2, at=T0 + timedelta(minutes=5))
    viejo = hecho(rol({"POS.ver", "CAJA.ver"}), version=1)
    resultado = correr(libro, nuevo, viejo)
    assert resultado.skipped == 1
    assert libro.registro[viejo["event_id"]][1].startswith("SUPERSEDED")
    assert len(versiones(libro, "ROLE", ROL)) == 1


def test_an_assignment_before_its_user_waits_and_projects_itself_later():
    libro = MemorySecurityProjection()
    asignacion = RoleAssignmentSnapshot(
        assignment_id=new_uuid(), user_id=USUARIO, role_id=ROL, scope_type="COMPANY",
        scope_id=new_uuid(), valid_from=None, valid_until=None, status="ACTIVE", reason="x")
    h = hecho(asignacion)
    correr(libro, h)
    assert libro.registro[h["event_id"]][0] == "ERROR"
    assert libro.registro[h["event_id"]][1].startswith("DEPENDENCY_MISSING")
    correr(libro, hecho(rol({"POS.ver"})), hecho(usuario()))
    assert libro.registro[h["event_id"]][0] == "OK"
    assert len(versiones(libro, "ROLE_ASSIGNMENT", asignacion.assignment_id)) == 1


def test_a_new_version_closes_the_previous_one_and_keeps_history():
    libro = MemorySecurityProjection()
    primero = hecho(rol({"POS.ver"}))
    segundo = hecho(rol(set()), version=2, base=primero["event_id"],
                    at=T0 + timedelta(hours=1))
    correr(libro, primero, segundo)
    v1, v2 = versiones(libro, "ROLE", ROL)
    assert v1["effective_to"] == v2["effective_from"] == T0 + timedelta(hours=1)
    assert v2["effective_to"] is None and v2["restrictive"] is False
    assert libro.conflicts == []


def test_an_incomplete_snapshot_is_an_error():
    libro = MemorySecurityProjection()
    h = hecho(rol({"POS.ver"}))
    del h["payload"]["snapshot"]["active"]
    correr(libro, h)
    assert libro.registro[h["event_id"]][0] == "ERROR"
    assert "ProjectionError" in libro.registro[h["event_id"]][1]


# ── criterio 7 ────────────────────────────────────────────────────────────
def test_a_concurrent_change_opens_a_conflict_and_the_restrictive_version_rules():
    libro = MemorySecurityProjection()
    de_a = hecho(rol({"POS.ver", "CAJA.ver"}), station=A)
    # B nunca vio la versión de A: cambia sobre nada (base None).
    de_b = hecho(rol({"CAJA.ver", "INVENTARIO.ver"}), station=B,
                 at=T0 + timedelta(minutes=1))
    correr(libro, de_a, de_b)
    [conflicto] = libro.conflicts
    assert conflicto["kind"] == "SECURITY_CONCURRENT_CHANGE"
    assert conflicto["details"]["current_event_id"] == de_a["event_id"]
    vigente = versiones(libro, "ROLE", ROL)[-1]
    assert vigente["restrictive"] is True
    assert vigente["snapshot"]["granted_codes"] == ["CAJA.ver"]


def test_a_chain_from_one_station_is_not_concurrent():
    libro = MemorySecurityProjection()
    uno = hecho(usuario(), station=A)
    dos = hecho(usuario(active=False), station=A, version=2, base=uno["event_id"])
    correr(libro, uno, dos)
    assert libro.conflicts == []
    assert versiones(libro, "USER", USUARIO)[-1]["snapshot"]["active"] is False


def test_a_stale_change_after_another_station_is_concurrent_and_inactive_wins():
    libro = MemorySecurityProjection()
    uno = hecho(usuario(active=False), station=A)
    otro = hecho(usuario(active=True), station=B, at=T0 + timedelta(minutes=1))
    correr(libro, uno, otro)
    assert [c["kind"] for c in libro.conflicts] == ["SECURITY_CONCURRENT_CHANGE"]
    assert versiones(libro, "USER", USUARIO)[-1]["snapshot"]["active"] is False


def test_an_identical_baseline_from_another_station_is_not_a_conflict():
    libro = MemorySecurityProjection()
    correr(libro, hecho(rol({"POS.ver"}), station=A),
           hecho(rol({"POS.ver"}), station=B, baseline=True))
    assert libro.conflicts == []


# ── criterio 8 ────────────────────────────────────────────────────────────
def test_same_username_with_another_id_collides_without_merging():
    libro = MemorySecurityProjection()
    otro_id = new_uuid()
    correr(libro, hecho(rol(set())), hecho(usuario(), station=A),
           hecho(usuario(user_id=otro_id), station=B))
    [conflicto] = libro.conflicts
    assert conflicto["kind"] == "SECURITY_IDENTITY_COLLISION"
    assert conflicto["details"]["existing"] == [{"aggregate_id": USUARIO, "station_id": A}]
    assert versiones(libro, "USER", USUARIO) and versiones(libro, "USER", otro_id)


def test_same_custom_role_name_with_another_id_collides():
    libro = MemorySecurityProjection()
    correr(libro, hecho(rol(set()), station=A),
           hecho(rol(set(), role_id=new_uuid()), station=B))
    assert [c["kind"] for c in libro.conflicts] == ["SECURITY_IDENTITY_COLLISION"]


def test_a_system_role_from_two_stations_is_not_a_conflict():
    libro = MemorySecurityProjection()
    cajero = SYSTEM_ROLE_UUIDS["cajero"]
    correr(libro, hecho(rol({"POS.ver"}, role_id=cajero, name="cajero"), station=A),
           hecho(rol({"POS.ver"}, role_id=cajero, name="cajero"), station=B, baseline=True))
    assert libro.conflicts == []
    assert len(versiones(libro, "ROLE", cajero)) == 2
