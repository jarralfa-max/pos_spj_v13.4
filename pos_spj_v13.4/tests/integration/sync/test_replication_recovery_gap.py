"""SDLC-SYNC-004 — un hueco de secuencia no detiene la recuperación de un equipo.

Un sobre MUERTO consume su número y nunca llega al central; el `last_sequence`
del central sólo avanza con números contiguos. Antes, una invitación de
RECUPERACIÓN devolvía ese contador contiguo como `resume_sequence`: el equipo
nuevo volvía a numerar desde ahí, reutilizaba números que el central ya tenía y
cada uno recibía CONFLICT `SEQUENCE_REUSED` — la estación dejaba de sincronizar.

Ahora la recuperación reanuda desde la secuencia máxima que conoce cualquiera de
las dos partes, y en la estación el sobre MUERTO es la lápida (motivo visible) que
explica el hueco sin detener el avance de `last_synced_sequence`.

Central en memoria (`MemoryCentralInbox`); el contrato del repositorio PostgreSQL
(`max_station_sequence`) corre contra PG real sólo en CI (`tests/integration/central_pg/`).
"""

from __future__ import annotations

import sqlite3

from backend.application.sync.device_provisioning import DeviceProvisioningService
from backend.application.sync.replication_outbox import ReplicationOutboxService
from backend.infrastructure.db.repositories.replication.unit_of_work import (
    ReplicationUnitOfWork,
)
from backend.shared.security.device_signature import generate_device_keypair
from backend.shared.sync.replication_envelope import ReplicationAck
from tests.integration.multi_station import Central, Station, _DirectTransport, _base_schema
from tests.integration.multi_station import multi_station  # noqa: F401  (fixture)


class _RechazaUno:
    """El central rechaza en firme un hecho (queda MUERTO en la estación)."""

    def __init__(self, real: _DirectTransport, rechazado: str) -> None:
        self._real, self._rechazado = real, rechazado

    def push(self, *, station_id, branch_id, envelopes):
        resto = [s for s in envelopes if s.event_id != self._rechazado]
        acuses = list(self._real.push(station_id=station_id, branch_id=branch_id,
                                      envelopes=resto)) if resto else []
        if len(resto) != len(envelopes):
            acuses.append(ReplicationAck(self._rechazado, "REJECTED",
                                         error_code="BAD_PAYLOAD", message="rechazado"))
        return acuses


def _secuencias_centrales(central: Central, station_id: str) -> list[int]:
    return sorted(h["sequence_no"] for h in central.facts_of(station_id))


def test_recuperacion_con_hueco_reanuda_desde_la_maxima_y_no_choca(multi_station, tmp_path):
    vieja: Station = multi_station.station()
    hechos = [vieja.record_cash_fact() for _ in range(3)]
    vieja.service = ReplicationOutboxService(
        _RechazaUno(multi_station.central.transport_for(vieja._emitida), hechos[1]["event_id"]))
    resultado = vieja.sync()
    assert resultado.dead == 1
    assert _secuencias_centrales(multi_station.central, vieja.station_id) == [1, 3]
    # En el central el contador contiguo se detiene en el hueco (es su semántica)…
    assert multi_station.central.inbox.stations[vieja.station_id]["last_sequence"] == 1
    # …pero en la estación el sobre MUERTO explica el hueco: el avance no se detiene.
    fila = vieja.conn.execute("SELECT last_synced_sequence FROM replication_stations"
                              " WHERE id=?", (vieja.station_id,)).fetchone()
    assert fila[0] == 3

    # El equipo se pierde: invitación de RECUPERACIÓN para la misma identidad.
    aprovisionamiento = DeviceProvisioningService(multi_station.central.inbox)
    invitacion = aprovisionamiento.create_invitation(
        branch_id=vieja.branch_id, workstation_type="POS", kind="RECOVERY",
        target_station_id=vieja.station_id)
    _, llave_publica = generate_device_keypair()
    vinculo = aprovisionamiento.enroll(code=invitacion.code, public_key=llave_publica)
    assert vinculo.station_id == vieja.station_id
    assert vinculo.resume_sequence == 3

    # El equipo nuevo, con base vacía, adopta la identidad y vuelve a vender.
    nueva = sqlite3.connect(tmp_path / "equipo_recuperado.sqlite")
    nueva.row_factory = sqlite3.Row
    _base_schema(nueva)
    if True:   # el arnés cierra la conexión al terminar
        with ReplicationUnitOfWork(nueva) as uow:
            uow.replication.adopt_identity(station_id=vinculo.station_id,
                                           branch_id=vinculo.branch_id,
                                           resume_sequence=vinculo.resume_sequence,
                                           now="2026-12-01T12:00:00+00:00")
        vieja.conn.close()
        vieja.conn = nueva
        vieja.service = ReplicationOutboxService(
            multi_station.central.transport_for(vieja._emitida))
        nuevos = [vieja.record_cash_fact() for _ in range(2)]
        resultado = vieja.sync()
        assert resultado.conflicts == 0, multi_station.central.inbox.conflicts
        assert resultado.synced == 2
        assert all(multi_station.central.has_event(h["event_id"]) for h in nuevos)
        assert _secuencias_centrales(multi_station.central, vieja.station_id) == [1, 3, 4, 5]
