"""SDLC-SEC-005 — el tope de solicitudes de `/sync/events` se cobra a la estación
AUTENTICADA, no a la cabecera `X-SPJ-Station-Id` que cualquiera puede escribir.

* Quien manda solicitudes sin credencial con el id de otra estación no le gasta
  su cuota (antes la dejaba en 429).
* Quien cambia el id en cada solicitud sin credencial no esquiva el tope: los
  intentos fallidos se cuentan por dirección de origen.
* La estación autenticada sigue topada, y lo que llega topado no se ingiere.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api.central_app import CentralSyncWorkflow, create_central_app
from backend.application.sync.station_admin import CentralStationAdmin
from backend.shared.ids import new_uuid
from tests.unit.central_sync.memory_inbox import MemoryCentralInbox


class _Conexion:
    def close(self):
        pass

    def rollback(self):
        pass


def _servidor(limite: int):
    libro = MemoryCentralInbox()
    app = create_central_app(CentralSyncWorkflow(lambda: _Conexion(), lambda _c: libro),
                             requests_per_minute=limite)
    emitida = CentralStationAdmin(libro).register(station_id=new_uuid(), branch_id=new_uuid(),
                                                  display_name="Caja 1")
    return libro, app, emitida


def _post(cliente, station_id, secreto=None):
    encabezados = {"X-SPJ-Station-Id": station_id}
    if secreto:
        encabezados["Authorization"] = f"Bearer {secreto}"
    return cliente.post("/api/v1/sync/events", json={"envelopes": []}, headers=encabezados)


def test_unauthenticated_requests_do_not_spend_the_quota_of_the_station_they_name():
    _, app, emitida = _servidor(2)
    intruso = TestClient(app, client=("203.0.113.9", 4000))
    caja = TestClient(app, client=("198.51.100.7", 4000))

    for _ in range(3):
        _post(intruso, emitida.station_id, "spjst_robado")

    assert _post(caja, emitida.station_id, emitida.secret).status_code == 200


def test_rotating_the_station_header_without_credentials_is_still_throttled():
    _, app, _ = _servidor(2)
    intruso = TestClient(app, client=("203.0.113.9", 4000))

    codigos = [_post(intruso, new_uuid()).status_code for _ in range(3)]

    assert codigos == [401, 401, 429]


def test_the_authenticated_station_is_throttled_and_nothing_is_ingested_past_the_limit():
    libro, app, emitida = _servidor(2)
    caja = TestClient(app, client=("198.51.100.7", 4000))
    antes = libro.commits

    codigos = [_post(caja, emitida.station_id, emitida.secret).status_code for _ in range(3)]

    assert codigos == [200, 200, 429]
    assert libro.commits - antes == 2


def test_a_throttled_station_does_not_throttle_another_station_behind_the_same_address():
    libro, app, emitida = _servidor(1)
    otra = CentralStationAdmin(libro).register(station_id=new_uuid(),
                                               branch_id=emitida.branch_id,
                                               display_name="Caja 2")
    sucursal = TestClient(app, client=("198.51.100.7", 4000))

    assert _post(sucursal, emitida.station_id, emitida.secret).status_code == 200
    assert _post(sucursal, emitida.station_id, emitida.secret).status_code == 429
    assert _post(sucursal, otra.station_id, otra.secret).status_code == 200
