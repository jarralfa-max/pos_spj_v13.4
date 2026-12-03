"""Transporte de replicación de ESTA estación y su ciclo periódico (SDLC-SYNC-005).

Antes el transporte nunca se componía (`cash_register_factory` caía siempre a
`MissingReplicationTransport`) y no había ciclo periódico. Ahora:

* La configuración sale de la vinculación del equipo con el servidor central
  (`device_enrollment`, migración 354: estación, sucursal y URL del central; la
  escribe el enrolamiento por un administrador, SDLC-ARQ-TERM-005) y de la llave
  privada Ed25519 del equipo en el almacén de secretos del sistema
  (`device_key_secret_name`). Ningún secreto vive en código ni en la base.
* Sin vinculación vigente, sin llave o con una URL que no es HTTPS, el transporte
  es `MissingReplicationTransport` con el motivo: el motor no toma sobres y no
  consume intentos.
* `run_station_replication` es la pasada que corre el shell cada minuto
  (`sync.replication`). El estado queda en `replication_stations` (`sync_status`,
  `last_error`, `last_sync_at`) y en el log.

La pasada corre en el hilo de la interfaz (dueño de la conexión SQLite), como el
resto de los ciclos del shell: por eso el tiempo de espera de red es corto.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlsplit

from backend.application.sync.replication_outbox import (
    MissingReplicationTransport,
    ReplicationCycleResult,
    ReplicationOutboxService,
    ReplicationTransport,
)

logger = logging.getLogger("spj.sync.station")

#: Espera de red de la pasada periódica (segundos): corre en el hilo de la interfaz.
BACKGROUND_TIMEOUT_S = 5.0

_SECRET_PREFIX = "sync.device_private_key."


def device_key_secret_name(station_id: str) -> str:
    """Nombre, en el almacén de secretos, de la llave privada del equipo."""
    return f"{_SECRET_PREFIX}{station_id}"


@dataclass(frozen=True)
class StationTransportConfig:
    station_id: str
    branch_id: str
    central_url: str


def read_enrollment(connection) -> StationTransportConfig | None:
    """La vinculación vigente de este equipo (ENROLLED), o None."""
    existe = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='device_enrollment'"
    ).fetchone()
    if existe is None:
        return None
    fila = connection.execute(
        "SELECT station_id, branch_id, central_url FROM device_enrollment"
        " WHERE status='ENROLLED' ORDER BY enrolled_at DESC LIMIT 1").fetchone()
    if fila is None:
        return None
    return StationTransportConfig(str(fila[0]), str(fila[1]), str(fila[2] or "").strip())


def _default_secret_store():
    from backend.security.secrets.default_secret_store import build_default_secret_store
    return build_default_secret_store()


def build_station_transport(connection, *, secret_store: Any = None,
                            timeout_s: float = BACKGROUND_TIMEOUT_S
                            ) -> tuple[StationTransportConfig | None, ReplicationTransport]:
    config = read_enrollment(connection)
    if config is None:
        return None, MissingReplicationTransport(
            "Este equipo no está vinculado al servidor central")
    if urlsplit(config.central_url).scheme != "https":
        return config, MissingReplicationTransport(
            "La URL del servidor central debe ser HTTPS")
    try:
        almacen = secret_store if secret_store is not None else _default_secret_store()
        llave = almacen.get_secret(device_key_secret_name(config.station_id))
    except Exception as exc:  # noqa: BLE001 — sin almacén no hay transporte, no hay caída
        logger.warning("replicación: no se pudo leer la llave del equipo (%s)", exc)
        llave = None
    if not llave:
        return config, MissingReplicationTransport(
            "No se encontró la llave de este equipo; vuelva a vincularlo")
    from backend.infrastructure.sync.http_transport import HttpReplicationTransport
    try:
        return config, HttpReplicationTransport(config.central_url, station_id=config.station_id,
                                                private_key=llave, timeout_s=timeout_s)
    except ValueError as exc:
        return config, MissingReplicationTransport(str(exc))


def run_station_replication(
        connection, *, secret_store: Any = None,
        transport_factory: Callable[[Any], tuple] | None = None,
        now: datetime | None = None) -> ReplicationCycleResult | None:
    """Una pasada del ciclo periódico. Sin vinculación no hace nada (None)."""
    if transport_factory is None:
        def transport_factory(conn):
            return build_station_transport(conn, secret_store=secret_store)
    config, transporte = transport_factory(connection)
    if config is None:
        return None
    ReplicationOutboxService.register_station(connection, station_id=config.station_id,
                                              branch_id=config.branch_id, now=now)
    _security_baseline(connection, config.station_id, now)
    resultado = ReplicationOutboxService(transporte).synchronize(
        connection, station_id=config.station_id, now=now)
    logger.info("replicación periódica %s: %s (enviados=%s sincronizados=%s reintentos=%s "
                "conflictos=%s muertos=%s)", config.station_id, resultado.status,
                resultado.sent, resultado.synced, resultado.retries, resultado.conflicts,
                resultado.dead)
    return resultado


def _security_baseline(connection, station_id: str, now: datetime | None) -> None:
    """Inventario inicial de seguridad (SDLC-SYNC-006, DV4), una sola vez por
    estación: con la marca puesta no hace nada. Si falla, la replicación del
    resto sigue y se reintenta en la próxima pasada (su transacción se revierte)."""
    from backend.application.security.security_baseline import SecurityBaselineUseCase
    try:
        SecurityBaselineUseCase().run(connection, station_id, now=now)
    except Exception as exc:  # noqa: BLE001 — la replicación del resto no se detiene
        logger.warning("replicación: el inventario inicial de seguridad falló (%s)", exc)


__all__ = [
    "BACKGROUND_TIMEOUT_S", "StationTransportConfig", "build_station_transport",
    "device_key_secret_name", "read_enrollment", "run_station_replication",
]
