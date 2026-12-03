"""p008 — Réplica central de seguridad con historia (SDLC-SYNC-006, Slice 7).

Las estaciones mandan la foto COMPLETA de cada usuario, rol (con sus permisos)
y asignación de rol con ámbito (`security_outbox`, migración 485). El central
guarda una VERSIÓN por foto proyectada, vigente desde el cambio: abrir una
versión cierra la anterior y nunca se borra. Responde «¿el usuario U tenía el
permiso P en la sucursal S en el instante T?» (`CentralPermissionQuery`).

* `central_security_versions`: `UNIQUE (kind, aggregate_id, version)`, un
  `event_id` por versión (FK a `sync_inbox`) y una EXCLUSIÓN que impide que dos
  versiones del mismo agregado se traslapen en el tiempo (`btree_gist`, de
  confianza desde PostgreSQL 13; se instala en `public`). `restrictive` marca la
  versión que rige mientras se resuelve un `SECURITY_CONCURRENT_CHANGE`.
* Vistas de lo vigente: usuarios, roles y asignaciones.
* `sync_stations.security_baseline_run_id`: la PRIMERA corrida del inventario
  inicial de seguridad aceptada de cada estación (D4, DV4).

Aditiva e idempotente. Carril `pg`: sólo corre contra PostgreSQL (CI
`central-postgres`). Reversa: `p008_down` borra las vistas, la tabla y la
columna; los hechos siguen en `sync_inbox` y se reproyectan.
"""

from __future__ import annotations

DDL = (
    "CREATE EXTENSION IF NOT EXISTS btree_gist SCHEMA public",
    """
    CREATE TABLE IF NOT EXISTS central_security_versions (
        id                UUID PRIMARY KEY,
        kind              TEXT NOT NULL CHECK (kind IN ('USER', 'ROLE', 'ROLE_ASSIGNMENT')),
        aggregate_id      UUID NOT NULL,
        version           INTEGER NOT NULL CHECK (version >= 1),
        effective_from    TIMESTAMPTZ NOT NULL,
        effective_to      TIMESTAMPTZ,
        snapshot          JSONB NOT NULL,
        restrictive       BOOLEAN NOT NULL DEFAULT false,
        event_id          UUID NOT NULL UNIQUE REFERENCES sync_inbox (event_id),
        source_station_id UUID NOT NULL,
        source_version    BIGINT,
        received_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (kind, aggregate_id, version),
        CHECK (effective_to IS NULL OR effective_to >= effective_from),
        EXCLUDE USING gist (kind WITH =, aggregate_id WITH =,
                            tstzrange(effective_from, effective_to, '[)') WITH &&)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_central_security_versions_at"
    " ON central_security_versions (kind, aggregate_id, effective_from)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_central_security_versions_open"
    " ON central_security_versions (kind, aggregate_id) WHERE effective_to IS NULL",
    """
    CREATE OR REPLACE VIEW central_security_users_current AS
    SELECT aggregate_id AS user_id, version, snapshot, restrictive, effective_from,
           event_id, source_station_id
    FROM central_security_versions WHERE kind = 'USER' AND effective_to IS NULL
    """,
    """
    CREATE OR REPLACE VIEW central_security_roles_current AS
    SELECT aggregate_id AS role_id, version, snapshot, restrictive, effective_from,
           event_id, source_station_id
    FROM central_security_versions WHERE kind = 'ROLE' AND effective_to IS NULL
    """,
    """
    CREATE OR REPLACE VIEW central_security_role_assignments_current AS
    SELECT aggregate_id AS assignment_id, version, snapshot, restrictive, effective_from,
           event_id, source_station_id
    FROM central_security_versions WHERE kind = 'ROLE_ASSIGNMENT' AND effective_to IS NULL
    """,
    "ALTER TABLE sync_stations ADD COLUMN IF NOT EXISTS security_baseline_run_id UUID",
)

DOWN = (
    "DROP VIEW IF EXISTS central_security_role_assignments_current",
    "DROP VIEW IF EXISTS central_security_roles_current",
    "DROP VIEW IF EXISTS central_security_users_current",
    # Para que una nueva p008 las reproyecte desde `sync_inbox`.
    "DELETE FROM central_projection_log WHERE event_id IN"
    " (SELECT event_id FROM sync_inbox WHERE event_type LIKE 'SECURITY\\_%')",
    "DROP TABLE IF EXISTS central_security_versions",
    "ALTER TABLE sync_stations DROP COLUMN IF EXISTS security_baseline_run_id",
)


def run(conn) -> None:
    with conn.cursor() as cur:
        for sentencia in DDL:
            cur.execute(sentencia)


def p008_down(conn) -> None:
    """Reversa: los hechos siguen en `sync_inbox`; reproyectar los reconstruye."""
    with conn.cursor() as cur:
        for sentencia in DOWN:
            cur.execute(sentencia)
        cur.execute("DELETE FROM schema_migrations WHERE version = 'p008'")


up = run
down = p008_down
