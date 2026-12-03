"""Consulta central «¿U tenía P en S en T?» (SDLC-SYNC-006, criterios 9 y 10).

Criterio 9: sobre una base temporal migrada con el motor oficial se arma un
estado de seguridad real, se replica con el inventario inicial (las mismas fotos
del publicador), se proyecta en el puerto en memoria y, para cada caso de la
tabla, la respuesta del central coincide con `PermissionQueryService` local
sobre la MISMA base.

Criterio 10: una revocación en T1 se ve como GRANTED en T1−1 s y DENIED en
T1+1 s; un usuario sin versiones da UNKNOWN, nunca GRANTED.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.application.configuracion.authorization import ConfiguracionAuthorizationPolicy
from backend.application.organization.org_structure_service import OrgStructureService
from backend.application.security.permission_query_service import PermissionQueryService
from backend.application.security.security_baseline import SecurityBaselineUseCase
from backend.application.sync.central_permission_query import CentralPermissionQuery
from backend.application.sync.central_projection import CentralProjector
from backend.application.sync.replication_outbox import ReplicationOutboxService
from backend.domain.security.replication_snapshot import RoleSnapshot, UserSecuritySnapshot
from backend.infrastructure.db.repositories.security.permission_repository import (
    SqlitePermissionRepository,
)
from backend.infrastructure.sync.replication_sources import DEFAULT_SOURCES
from backend.security.credentials.password_hasher import BcryptPasswordHasher
from backend.security.credentials.password_policy import PasswordPolicy
from backend.security.permissions.codes import is_granted, normalize_permission
from backend.security.provisioning.installation_repository import SqliteInstallationRepository
from backend.security.provisioning.provision_installation_use_case import (
    ProvisionInstallationUseCase,
)
from backend.security.provisioning.recovery_code_repository import SqliteRecoveryCodeRepository
from backend.shared.ids import new_uuid
from tests.unit.central_sync.memory_inbox import MemorySecurityProjection

ESTACION = "01900000-0000-7000-8000-00000000e003"


# ── estado local real ──────────────────────────────────────────────────────
def _rol(conn, nombre, *codigos):
    rid = new_uuid()
    conn.execute("INSERT INTO roles (id, nombre) VALUES (?, ?)", (rid, nombre))
    for codigo in codigos:
        modulo, accion = codigo.split(".", 1)
        conn.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
                     " VALUES (?,?,?,?,1)", (new_uuid(), rid, modulo, accion))
    return rid


def _usuario(conn, rol, sucursal):
    uid = new_uuid()
    conn.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                 " activo) VALUES (?,?,?,?,?,?,1)", (uid, rol, f"{rol}-{uid[-6:]}", "x", rol,
                                                     sucursal))
    return uid


def _asignar(conn, user, role_id, scope_type, scope_id, *, hasta=None, revocada=False):
    conn.execute("INSERT INTO user_role_assignments (id, user_id, role_id, scope_type, scope_id,"
                 " valid_until, status, reason, created_at, revoked_at) VALUES"
                 " (?,?,?,?,?,?,?,'prueba','2026-01-01',?)",
                 (new_uuid(), user, role_id, scope_type, scope_id, hasta,
                  "REVOKED" if revocada else "ACTIVE", "2026-02-01" if revocada else None))


@pytest.fixture(scope="module")
def mundo(tmp_path_factory):
    from migrations.engine import up

    conn = sqlite3.connect(tmp_path_factory.mktemp("central_query") / "erp.sqlite")
    conn.row_factory = sqlite3.Row
    up(conn)
    ProvisionInstallationUseCase(
        conn, installation_repository=SqliteInstallationRepository(conn),
        recovery_code_repository=SqliteRecoveryCodeRepository(conn),
        password_hasher=BcryptPasswordHasher(), password_policy=PasswordPolicy(),
    ).execute(company_name="SPJ", company_rfc="SPJ010101AAA", branch_name="Centro",
              branch_address="x", workstation_name="Caja 1", owner_username="dueno",
              owner_password="Correct-Horse-9!", owner_full_name="Dueño",
              owner_recovery_contact="d@example.com",
              now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    conn.commit()
    centro, empresa = conn.execute(
        "SELECT initial_branch_id, company_id FROM installation").fetchone()
    dueno = conn.execute("SELECT id FROM usuarios WHERE usuario='dueno'").fetchone()[0]
    svc = OrgStructureService(conn, authorization=ConfiguracionAuthorizationPolicy
                              .permissive_for_tests(), actor=lambda: dueno)
    norte = svc.create_unit(unit_type="REGION", code="NORTE", name="Norte").id
    chihuahua = svc.create_branch(code="CHI", name="Chihuahua", parent_id=norte).id

    basico = _rol(conn, "t_basico", "POS.ver", "CLIENTES.buscar")
    inventario = _rol(conn, "t_inventario", "INVENTARIO.ver")
    u = SimpleNamespace(centro=centro, chihuahua=chihuahua, dueno=dueno)
    u.por_rol = _usuario(conn, "t_basico", centro)
    u.revoca = _usuario(conn, "t_basico", centro)
    conn.execute("INSERT INTO usuarios_sucursales (usuario_id, sucursal_id) VALUES (?,?)",
                 (u.revoca, chihuahua))
    conn.execute("INSERT INTO usuario_permisos (id, usuario_id, modulo, accion, permitido)"
                 " VALUES (?,?,'CLIENTES','buscar',0)", (new_uuid(), u.revoca))
    conn.execute("INSERT INTO usuario_sucursal_permisos (id, usuario_id, sucursal_id, modulo,"
                 " accion, permitido) VALUES (?,?,?,'CLIENTES','buscar',1)",
                 (new_uuid(), u.revoca, chihuahua))
    u.admin = _usuario(conn, "admin", centro)
    u.region = _usuario(conn, "t_basico", centro)
    _asignar(conn, u.region, inventario, "ORG_UNIT", norte)
    u.vencida = _usuario(conn, "t_basico", centro)
    _asignar(conn, u.vencida, inventario, "COMPANY", empresa, hasta="2020-01-01")
    _asignar(conn, u.vencida, inventario, "ORG_UNIT", norte, revocada=True)
    conn.commit()

    # La estación replica su inventario inicial; el central lo proyecta.
    ReplicationOutboxService.register_station(conn, station_id=ESTACION, branch_id=centro)
    SecurityBaselineUseCase().run(conn, ESTACION)
    libro = MemorySecurityProjection()
    fuente = next(f for f in DEFAULT_SOURCES if f.table == "security_outbox")
    versiones: dict[str, int] = {}
    for fila in conn.execute("SELECT * FROM security_outbox ORDER BY created_at, rowid"):
        evento, agregado = fuente.normalize(dict(fila), station_branch_id=centro)
        versiones[evento["entity_id"]] = versiones.get(evento["entity_id"], 0) + 1
        libro.hechos.append({
            "event_id": evento["event_id"], "event_type": evento["event_name"],
            "aggregate_type": agregado, "aggregate_id": evento["entity_id"],
            "aggregate_version": versiones[evento["entity_id"]], "branch_id": centro,
            "station_id": ESTACION,
            "occurred_at": datetime.fromisoformat(evento["timestamp"]),
            "payload": json.loads(json.dumps(evento["payload"]))})
    for f in conn.execute("SELECT id, parent_id, unit_type, status FROM org_units"):
        libro.org_units[str(f["id"])] = {"parent_id": f["parent_id"],
                                         "unit_type": f["unit_type"], "status": f["status"]}
    resultado = CentralProjector(libro).run_once()
    assert resultado.errors == 0 and resultado.projected == len(libro.hechos)
    u.conn, u.libro = conn, libro
    yield u
    conn.close()


CODIGOS = ("POS.ver", "CLIENTES.buscar", "INVENTARIO.ver", "CAJA.ver")


@pytest.mark.parametrize("caso", ["por_rol", "revoca", "admin", "region", "vencida", "dueno"])
@pytest.mark.parametrize("sucursal", ["centro", "chihuahua"])
def test_central_answers_like_the_local_permission_query(mundo, caso, sucursal):
    usuario, sitio = getattr(mundo, caso), getattr(mundo, sucursal)
    local = PermissionQueryService(SqlitePermissionRepository(mundo.conn)
                                   ).permission_codes_for_user(usuario, sitio)
    central = CentralPermissionQuery(mundo.libro)
    ahora = datetime.now(timezone.utc)
    for codigo in CODIGOS:
        decision = central.has_permission(usuario, codigo, sitio, ahora)
        esperado = is_granted(local, normalize_permission(codigo))
        assert decision.status == ("GRANTED" if esperado else "DENIED"), (caso, sucursal, codigo)
        assert decision.versions, "la respuesta dice qué versiones usó"


def test_the_table_covers_every_layer(mundo):
    """Que la tabla de arriba no pase por casos vacíos."""
    c = CentralPermissionQuery(mundo.libro)
    ahora = datetime.now(timezone.utc)
    assert c.has_permission(mundo.por_rol, "POS.ver", mundo.centro, ahora).explanation[
        "origin"] == "ROL"
    assert c.has_permission(mundo.revoca, "CLIENTES.buscar", mundo.centro, ahora).status == \
        "DENIED"
    restituye = c.has_permission(mundo.revoca, "CLIENTES.buscar", mundo.chihuahua, ahora)
    assert restituye.status == "GRANTED" and restituye.explanation["restores_denial"] is True
    assert c.has_permission(mundo.admin, "CAJA.ver", mundo.centro, ahora).explanation[
        "origin"] == "ACCESO_TOTAL"
    assert c.has_permission(mundo.region, "INVENTARIO.ver", mundo.chihuahua, ahora).granted
    assert not c.has_permission(mundo.region, "INVENTARIO.ver", mundo.centro, ahora).granted
    assert not c.has_permission(mundo.vencida, "INVENTARIO.ver", mundo.chihuahua, ahora).granted


# ── criterio 10 ────────────────────────────────────────────────────────────
T0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
T1 = T0 + timedelta(hours=3)


def _hecho(foto, *, version, at, base=None):
    tipo = "user" if foto.kind == "USER" else "role"
    return {"event_id": new_uuid(), "event_type": f"SECURITY_{foto.kind}_SNAPSHOT",
            "aggregate_type": f"security.{tipo}", "aggregate_id": foto.aggregate_id,
            "aggregate_version": version, "branch_id": "s", "station_id": ESTACION,
            "occurred_at": at, "payload": {"snapshot": foto.to_dict(), "base_event_id": base,
                                           "changed_at": at.isoformat(), "baseline": False}}


def test_a_revocation_at_t1_is_granted_before_and_denied_after():
    libro = MemorySecurityProjection()
    rol_id, user_id, sucursal = new_uuid(), new_uuid(), new_uuid()
    rol = _hecho(RoleSnapshot(rol_id, "t_rol", True, frozenset({"POS.ver"})), version=1, at=T0)
    libro.hechos += [
        rol,
        _hecho(UserSecuritySnapshot(user_id, "ana", "Ana", rol_id, sucursal, frozenset(), True),
               version=1, at=T0),
        _hecho(RoleSnapshot(rol_id, "t_rol", True, frozenset()), version=2, at=T1,
               base=rol["event_id"])]
    CentralProjector(libro).run_once()
    consulta = CentralPermissionQuery(libro)
    antes = consulta.has_permission(user_id, "POS.ver", sucursal, T1 - timedelta(seconds=1))
    despues = consulta.has_permission(user_id, "POS.ver", sucursal, T1 + timedelta(seconds=1))
    assert (antes.status, despues.status) == ("GRANTED", "DENIED")
    assert antes.versions[f"ROLE:{rol_id}"] == rol["event_id"]
    assert antes.versions[f"ROLE:{rol_id}"] != despues.versions[f"ROLE:{rol_id}"]


def test_an_unknown_user_is_unknown_never_granted():
    libro = MemorySecurityProjection()
    decision = CentralPermissionQuery(libro).has_permission(new_uuid(), "POS.ver", "s", T0)
    assert decision.status == "UNKNOWN" and not decision.granted


def test_before_its_first_version_a_user_is_unknown_and_an_inactive_one_is_denied():
    libro = MemorySecurityProjection()
    rol_id, user_id = new_uuid(), new_uuid()
    activo = UserSecuritySnapshot(user_id, "ana", "Ana", rol_id, "s", frozenset(), True)
    baja = UserSecuritySnapshot(user_id, "ana", "Ana", rol_id, "s", frozenset(), False)
    libro.hechos += [_hecho(RoleSnapshot(rol_id, "admin", True, frozenset()), version=1, at=T0),
                     _hecho(activo, version=1, at=T0), _hecho(baja, version=2, at=T1)]
    CentralProjector(libro).run_once()
    consulta = CentralPermissionQuery(libro)
    assert consulta.has_permission(user_id, "POS.ver", "s", T0 - timedelta(seconds=1)
                                   ).status == "UNKNOWN"
    assert consulta.has_permission(user_id, "POS.ver", "s", T0 + timedelta(seconds=1)
                                   ).status == "GRANTED"
    baja_decision = consulta.has_permission(user_id, "POS.ver", "s", T1 + timedelta(seconds=1))
    assert (baja_decision.status, baja_decision.explanation["origin"]) == (
        "DENIED", "USUARIO_INACTIVO")
