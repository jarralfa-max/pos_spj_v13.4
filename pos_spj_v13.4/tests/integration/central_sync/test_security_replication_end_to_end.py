"""Seguridad de la estación ADMIN al central y de vuelta a la consulta
(SDLC-SYNC-006, criterio 12).

Estación: base SQLite migrada con el motor oficial, el caso de uso REAL que
cambia los permisos de un rol (`SaveRolePermissionsUseCase`), el inventario
inicial y el motor único de replicación con `HttpReplicationTransport`.
Servidor: `create_central_app` (FastAPI) + ingesta + proyección, con el libro y
la proyección en MEMORIA (simulación; contra PostgreSQL real lo cubre
`tests/integration/central_pg/test_security_projection_pg.py`).

1. La estación ADMIN cambia un rol.
2. La replicación lo sube por la API.
3. El central lo proyecta como una versión nueva.
4. `has_permission` refleja el cambio desde su instante.

La estación nunca habla con PostgreSQL: sólo con la API (SDLC-ARQ-HYB-004).
"""

from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.api.central_app import CentralSyncWorkflow, create_central_app
from backend.application.commands.settings_commands import SaveRolePermissionsCommand
from backend.application.configuracion.authorization import ConfiguracionAuthorizationPolicy
from backend.application.security.security_baseline import SecurityBaselineUseCase
from backend.application.sync.central_permission_query import CentralPermissionQuery
from backend.application.sync.replication_outbox import ReplicationOutboxService
from backend.application.sync.station_admin import CentralStationAdmin
from backend.application.use_cases.save_role_permissions_use_case import (
    SaveRolePermissionsUseCase,
)
from backend.infrastructure.sync.http_transport import HttpReplicationTransport
from backend.shared.ids import new_uuid
from tests.unit.central_sync.memory_inbox import MemoryCentralInbox, MemorySecurityProjection

SUCURSAL_LOCAL = "01900000-0000-7000-8000-000000000001"


class _Conexion:
    def close(self):
        pass

    def rollback(self):
        pass


class _ProyeccionDelLibro(MemorySecurityProjection):
    """La proyección lee lo APLICADO del libro central, como `sync_inbox`."""

    def __init__(self, libro: MemoryCentralInbox) -> None:
        super().__init__()
        self._libro = libro

    def pending_facts(self, *, projector, limit, retry_errors=False):
        self.hechos = [{"event_id": eid, "event_type": f["event_type"],
                        "aggregate_type": f["aggregate"][0], "aggregate_id": f["aggregate"][1],
                        "aggregate_version": f["aggregate_version"],
                        "branch_id": f["branch_id"], "station_id": f["station_id"],
                        "occurred_at": f["occurred_at"], "payload": f["payload"]}
                       for eid, f in self._libro.facts.items() if f["status"] == "APPLIED"]
        return super().pending_facts(projector=projector, limit=limit,
                                     retry_errors=retry_errors)


class _Concede:
    def has_permission(self, user_id, code):
        return True


@pytest.fixture
def mundo(tmp_path):
    from migrations.engine import up

    libro = MemoryCentralInbox()
    proyeccion = _ProyeccionDelLibro(libro)
    app = create_central_app(CentralSyncWorkflow(lambda: _Conexion(), lambda _c: libro,
                                                 lambda _c: proyeccion),
                             requests_per_minute=1000)
    cliente = TestClient(app, base_url="http://testserver")
    emitida = CentralStationAdmin(libro).register(
        station_id=new_uuid(), branch_id=new_uuid(), display_name="Oficina",
        workstation_type="ADMIN")

    db = sqlite3.connect(tmp_path / "estacion.sqlite")
    db.row_factory = sqlite3.Row
    up(db)
    admin, ana, rol = new_uuid(), new_uuid(), new_uuid()
    db.execute("INSERT INTO roles (id, nombre) VALUES (?, 't_cajero')", (rol,))
    db.execute("INSERT INTO rol_permisos (id, rol_id, modulo, accion, permitido)"
               " VALUES (?,?,'CLIENTES','buscar',1)", (new_uuid(), rol))
    for uid, nombre, rol_nombre in ((admin, "jefa", "admin"), (ana, "ana", "t_cajero")):
        db.execute("INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id,"
                   " activo) VALUES (?,?,?,?,?,?,1)",
                   (uid, nombre, nombre, "$secreto", rol_nombre, SUCURSAL_LOCAL))
    db.commit()
    ReplicationOutboxService.register_station(db, station_id=emitida.station_id,
                                              branch_id=emitida.branch_id)
    motor = ReplicationOutboxService(HttpReplicationTransport(
        "http://testserver", station_id=emitida.station_id, secret=emitida.secret,
        client=cliente, allow_insecure_localhost=True), rng=random.Random(5))
    yield type("Mundo", (), dict(db=db, libro=libro, proyeccion=proyeccion, motor=motor,
                                 emitida=emitida, admin=admin, ana=ana, rol=rol))
    db.close()


def _sincronizar(m) -> int:
    subidos = 0
    while True:
        resultado = m.motor.synchronize(m.db, station_id=m.emitida.station_id)
        subidos += resultado.synced
        if resultado.sent == 0:
            return subidos


def test_an_admin_role_change_reaches_the_central_permission_query(mundo):
    m = mundo
    # La estación entra al ciclo: su inventario inicial llega y se proyecta.
    assert SecurityBaselineUseCase().run(m.db, m.emitida.station_id) > 0
    assert _sincronizar(m) > 0
    consulta = CentralPermissionQuery(m.proyeccion)
    antes = datetime.now(timezone.utc)
    assert consulta.has_permission(m.ana, "CLIENTES.buscar", SUCURSAL_LOCAL, antes).granted

    # 1. La estación ADMIN le quita el permiso al rol con el caso de uso real.
    SaveRolePermissionsUseCase(m.db, ConfiguracionAuthorizationPolicy(_Concede())).execute(
        SaveRolePermissionsCommand(
            operation_id=new_uuid(), branch_id=SUCURSAL_LOCAL, user_id=m.admin,
            role_id=m.rol, permissions=({"module": "CLIENTES", "action": "buscar",
                                         "allowed": False},)))
    # 2. La replicación lo sube por la API; 3. el central lo proyecta.
    assert _sincronizar(m) == 1
    despues = datetime.now(timezone.utc)
    versiones = m.proyeccion.security_versions("ROLE", m.rol)
    assert len(versiones) == 2 and versiones[-1]["snapshot"]["granted_codes"] == []
    assert m.proyeccion.conflicts == []

    # 4. La consulta refleja el cambio desde su instante, no antes.
    assert consulta.has_permission(m.ana, "CLIENTES.buscar", SUCURSAL_LOCAL, antes).granted
    decision = consulta.has_permission(m.ana, "CLIENTES.buscar", SUCURSAL_LOCAL, despues)
    assert decision.status == "DENIED"
    assert decision.versions[f"ROLE:{m.rol}"] == versiones[-1]["event_id"]
    # Lo que viajó nunca llevó la contraseña.
    assert all("$secreto" not in str(f["payload"]) for f in m.libro.facts.values())


def test_the_station_side_never_imports_a_postgresql_driver():
    """La guardia de SDLC-ARQ-HYB-004 sigue en verde con el código nuevo."""
    from tests.architecture.test_station_never_talks_to_postgresql import violations_in_source
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[3]
    for rel in ("backend/application/security/security_change_publisher.py",
                "backend/application/security/security_baseline.py",
                "backend/application/sync/central_permission_query.py",
                "backend/infrastructure/db/repositories/security/security_outbox_repository.py"):
        assert violations_in_source((raiz / rel).read_text(encoding="utf-8")) == [], rel
