"""Nonces de las firmas de equipo en el PostgreSQL central (SDLC-SEC-005).

Mismo contrato que `NonceCache.add(key, now) -> bool`, pero compartido por
todas las réplicas de la API y persistente ante un reinicio: la llave primaria
de `central_device_nonces` (migración p009) decide qué proceso lo consume.

Cada consulta usa su PROPIA conexión y la confirma en el acto: el nonce queda
consumido aunque la solicitud que lo trajo termine en reversa (una acción de
sólo lectura no confirma nada). Si la base falla, la excepción sube y la
solicitud no se acepta.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

from backend.shared.security.device_signature import MAX_SKEW_SECONDS


class PostgresNonceStore:
    def __init__(self, connection_factory: Callable,
                 ttl_seconds: int = MAX_SKEW_SECONDS * 2) -> None:
        self._connect = connection_factory
        self._ttl = ttl_seconds

    def add(self, key: str, now: float) -> bool:
        instante = datetime.fromtimestamp(now, tz=timezone.utc)
        conexion = self._connect()
        try:
            with conexion.cursor() as cur:
                cur.execute("DELETE FROM central_device_nonces WHERE seen_at < %s",
                            (instante - timedelta(seconds=self._ttl),))
                cur.execute("INSERT INTO central_device_nonces (nonce_key, seen_at)"
                            " VALUES (%s, %s) ON CONFLICT (nonce_key) DO NOTHING",
                            (key, instante))
                nuevo = cur.rowcount == 1
            conexion.commit()
            return nuevo
        except Exception:
            try:
                conexion.rollback()
            except Exception:
                pass
            raise
        finally:
            conexion.close()


__all__ = ["PostgresNonceStore"]
