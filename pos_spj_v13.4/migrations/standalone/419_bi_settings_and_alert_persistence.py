"""419 — parámetros de BI gobernados y alertas analíticas persistidas (SDLC-BI-002).

* Sincroniza el catálogo de parámetros gobernados: agrega las definiciones
  `bi.*` (umbrales, ventana de pronóstico, meta). Sus valores por omisión son
  los que `BiSettingsService` usaba en memoria, así que nada cambia hasta que
  alguien los edita.
* `analytical_alert_rules`: una fila por regla (tipo de alerta + métrica) con un
  id UUIDv7 estable. Antes cada evaluación inventaba un id nuevo.
* `analytical_alerts`: las alertas evaluadas y su ciclo de vida (reconocer,
  resolver, descartar), con quién y cuándo. Antes vivían sólo en memoria, sin
  enfriamiento entre evaluaciones.

Sólo agrega. Idempotente. Reversa: borrar las dos tablas, las definiciones
`bi.*` de `configuration_definitions` y la versión 419 de `schema_migrations`.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("spj.migrations.419")


def _tabla(conn, nombre: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (nombre,)).fetchone() is not None


def run(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS analytical_alert_rules (
            id          TEXT NOT NULL PRIMARY KEY,
            alert_type  TEXT NOT NULL,
            metric_key  TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            UNIQUE (alert_type, metric_key)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS analytical_alerts (
            id               TEXT NOT NULL PRIMARY KEY,
            rule_id          TEXT NOT NULL REFERENCES analytical_alert_rules(id),
            alert_type       TEXT NOT NULL,
            severity         TEXT NOT NULL,
            title            TEXT NOT NULL,
            message          TEXT NOT NULL,
            branch_id        TEXT NOT NULL,
            target_id        TEXT NOT NULL,
            evidence_json    TEXT NOT NULL,
            fingerprint      TEXT NOT NULL,
            status           TEXT NOT NULL CHECK (status IN (
                'OPEN','ACKNOWLEDGED','IN_PROGRESS','RESOLVED','DISMISSED','EXPIRED')),
            created_at       TEXT NOT NULL,
            acknowledged_by  TEXT,
            acknowledged_at  TEXT,
            resolved_by      TEXT,
            resolved_at      TEXT,
            reason           TEXT,
            updated_at       TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS ix_analytical_alerts_fingerprint "
                 "ON analytical_alerts (fingerprint, created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_analytical_alerts_status "
                 "ON analytical_alerts (status, created_at)")
    if _tabla(conn, "configuration_definitions"):
        from backend.application.settings.catalog import sync_configuration_catalog

        count = sync_configuration_catalog(conn)
        logger.info("419: %d definiciones de configuración sincronizadas.", count)
    else:
        logger.info("419: sin tablas de configuración; catálogo sin sincronizar.")
    conn.commit()


up = run
