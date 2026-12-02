"""Salud real del servidor central (SDLC-ARQ-HYB-003).

Antes `/health` respondía «ok» sin consultar la base. Ahora abre una conexión,
ejecuta `SELECT 1` y compara las migraciones aplicadas (`schema_migrations`) con
el carril PostgreSQL de este código (`backend.infrastructure.db.migrations.engine.PG_MIGRATIONS`):

* base inalcanzable → `error` (el detalle sólo va al log: puede traer la cadena
  de conexión);
* base viva con migraciones pendientes → `degraded`;
* todo al día → `ok`.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Sequence

logger = logging.getLogger("spj.central.health")


def _expected_versions() -> list[str]:
    from backend.infrastructure.db.migrations.engine import PG_MIGRATIONS
    return [m.version for m in PG_MIGRATIONS]


def probe_central_database(connection_factory: Callable[[], Any], *,
                           expected: Sequence[str] | None = None) -> tuple[bool, dict]:
    esperadas = list(expected if expected is not None else _expected_versions())
    try:
        conexion = connection_factory()
    except Exception:
        logger.exception("salud: no se pudo conectar al PostgreSQL central")
        return False, {"status": "error", "database": "unreachable"}
    try:
        try:
            with conexion.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        except Exception:
            logger.exception("salud: el PostgreSQL central no responde")
            return False, {"status": "error", "database": "unreachable"}
        try:
            with conexion.cursor() as cur:
                cur.execute("SELECT version FROM schema_migrations")
                aplicadas = {str(f[0]) for f in cur.fetchall()}
        except Exception:
            logger.warning("salud: el PostgreSQL central no tiene schema_migrations")
            aplicadas = set()
        pendientes = [v for v in esperadas if v not in aplicadas]
        ultima = next((v for v in reversed(esperadas) if v in aplicadas), None)
        cuerpo = {"status": "ok" if not pendientes else "degraded", "database": "ok",
                  "schema": {"expected": esperadas[-1] if esperadas else None,
                             "applied": ultima, "pending": pendientes}}
        return not pendientes, cuerpo
    finally:
        try:
            conexion.rollback()
        except Exception:
            pass
        try:
            conexion.close()
        except Exception:
            pass


__all__ = ["probe_central_database"]
