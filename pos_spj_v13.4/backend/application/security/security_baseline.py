"""Inventario inicial de seguridad de una estación (SDLC-SYNC-006, caso 8, DV4).

Todas las instalaciones de hoy ya tienen usuarios, roles y asignaciones que
nunca pasaron por el publicador. La primera vez que la estación entra al ciclo
de replicación escribe UNA foto de cada rol, cada usuario y cada asignación
(en ese orden: las dependencias primero), todas con `baseline=true` y el mismo
`baseline_run_id`. Lo marca en `replication_stations.security_baseline_at`
en la MISMA transacción: si algo falla no queda nada a medias y se reintenta
en el siguiente ciclo; una vez marcado no se repite.

El central acepta el inventario desde cualquier estación enrolada, pero sólo el
primero (`baseline_run_id`) de cada estación (D4).

Sin contraseñas ni bloqueos (D5): son las mismas fotos del publicador.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from backend.application.security.security_change_publisher import SecurityChangePublisher
from backend.infrastructure.db.repositories.replication.unit_of_work import (
    ReplicationUnitOfWork,
)
from backend.shared.ids import new_uuid

logger = logging.getLogger("spj.sync.security_baseline")


class SecurityBaselineUseCase:
    def run(self, connection, station_id: str, *, now: datetime | None = None) -> int:
        """Escribe el inventario si falta. Devuelve cuántas fotos escribió (0 si ya
        estaba hecho o la base es anterior a la 485)."""
        instante = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        publicador = SecurityChangePublisher(connection)
        with ReplicationUnitOfWork(connection) as uow:
            repo = uow.replication
            if repo.get_station(station_id) is None:
                raise LookupError("Estación de sincronización no registrada")
            if (not repo.supports_security_baseline() or not publicador.available()
                    or repo.security_baseline_at(station_id)):
                return 0
            corrida = new_uuid()
            ids = publicador.aggregate_ids()
            escritas = 0
            for role_id in ids["roles"]:
                publicador.publish_role(role_id, baseline_run_id=corrida)
                escritas += 1
            for user_id in ids["users"]:
                publicador.publish_user(user_id, baseline_run_id=corrida)
                escritas += 1
            for assignment_id in ids["assignments"]:
                publicador.publish_assignment(assignment_id, baseline_run_id=corrida)
                escritas += 1
            repo.mark_security_baseline(station_id=station_id, now=instante)
        logger.info("seguridad: inventario inicial de la estación %s (%s fotos, corrida %s)",
                    station_id, escritas, corrida)
        return escritas


__all__ = ["SecurityBaselineUseCase"]
