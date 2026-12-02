"""p007 — capacidades de las estaciones ya enroladas (SDLC-SEC-003, decisión 2026-12-01).

El central valida cada sobre contra las capacidades de la estación. Las que ya
estaban enroladas tienen `capabilities` vacío: se les asignan las de su tipo y se
deja registro en `central_device_events` (`CAPABILITIES_ASSIGNED`). Una estación
sin tipo no recibe ninguna: sus hechos van a cuarentena y el administrador la ve
en conflictos (falla cerrado). Idempotente: sólo toca estaciones con
`capabilities` vacío. Carril `pg`: sólo corre contra PostgreSQL (CI `central-postgres`).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from backend.domain.sync.station_capabilities import CAPABILITIES_BY_STATION_TYPE
from backend.shared.ids import new_uuid


def run(conn) -> None:
    ahora = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT id, workstation_type FROM sync_stations"
                    " WHERE COALESCE(array_length(capabilities, 1), 0) = 0"
                    " AND status <> 'RETIRED'")
        for station_id, tipo in cur.fetchall():
            capacidades = sorted(CAPABILITIES_BY_STATION_TYPE.get(
                str(tipo or "").strip().upper(), frozenset()))
            if not capacidades:
                continue
            cur.execute("UPDATE sync_stations SET capabilities = %s WHERE id = %s",
                        (capacidades, station_id))
            cur.execute(
                "INSERT INTO central_device_events (id, station_id, event, detail, occurred_at)"
                " VALUES (%s, %s, 'CAPABILITIES_ASSIGNED', %s::jsonb, %s)",
                (new_uuid(), station_id,
                 json.dumps({"workstation_type": tipo, "capabilities": capacidades,
                             "source": "p007", "decision": "SDLC-SEC-003 2026-12-01"}),
                 ahora))


up = run
