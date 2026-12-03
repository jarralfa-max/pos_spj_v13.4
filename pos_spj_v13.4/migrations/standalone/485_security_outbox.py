"""485 — Outbox de seguridad hacia el servidor central (SDLC-SYNC-006, Slice 7).

1. `security_outbox`: cada cambio de un usuario, un rol (con sus permisos) o
   una asignación de rol con ámbito deja aquí la foto COMPLETA del agregado, en
   la misma transacción que el cambio (`SecurityChangePublisher`). Mismas
   columnas que `org_outbox` más `status`. Es un outbox SÓLO-REPLICACIÓN: el
   motor único de replicación es su único lector (`replication_sources`).
   Nunca lleva contraseñas, intentos fallidos ni bloqueos por contraseña (D5).
2. `replication_stations.security_baseline_at`: cuándo la estación escribió su
   inventario inicial de seguridad. Nula = pendiente (DV4).

Sólo agrega una tabla, un índice y una columna nula. Idempotente. Ninguna
tabla de seguridad cambia.

Reversa: borrar `security_outbox` y dejar nula la columna (o quitarla con
`ALTER TABLE replication_stations DROP COLUMN security_baseline_at`).
"""

from __future__ import annotations

_DDL = (
    """
    CREATE TABLE IF NOT EXISTS security_outbox (
        id TEXT NOT NULL PRIMARY KEY,
        event_name TEXT NOT NULL,
        aggregate_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        operation_id TEXT,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING'
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_security_outbox_created ON security_outbox(created_at)",
    "CREATE INDEX IF NOT EXISTS ix_security_outbox_entity"
    " ON security_outbox(aggregate_type, entity_id, created_at)",
)


def _columns(conn, table: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table}")')}


def run(conn) -> None:
    for sql in _DDL:
        conn.execute(sql)
    columnas = _columns(conn, "replication_stations")
    # Sin la 350 no hay estación que marcar: la columna nace con ella.
    if columnas and "security_baseline_at" not in columnas:
        conn.execute("ALTER TABLE replication_stations ADD COLUMN security_baseline_at TEXT")
    conn.commit()


up = run
