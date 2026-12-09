"""p009 — Nonces de las firmas de equipo, compartidos (SDLC-SEC-005).

`NonceCache` vivía en la memoria de un proceso: con dos réplicas de la API, o
tras reiniciarla, la misma solicitud firmada se aceptaba otra vez dentro de la
ventana de `MAX_SKEW_SECONDS`. `central_device_nonces` guarda cada nonce usado
(`<estación>:<nonce>`) con su instante; la llave primaria hace que sólo un
proceso pueda consumirlo. `PostgresNonceStore` purga lo que ya salió de la
ventana.

Aditiva e idempotente. Carril `pg`: sólo corre contra PostgreSQL (CI
`central-postgres`). Reversa: `p009_down` borra la tabla; sólo se pierde la
memoria de nonces de los últimos minutos.
"""

from __future__ import annotations

DDL = (
    """
    CREATE TABLE IF NOT EXISTS central_device_nonces (
        nonce_key TEXT PRIMARY KEY,
        seen_at   TIMESTAMPTZ NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_central_device_nonces_seen_at"
    " ON central_device_nonces (seen_at)",
)


def run(conn) -> None:
    with conn.cursor() as cur:
        for sentencia in DDL:
            cur.execute(sentencia)


def p009_down(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS central_device_nonces")
        cur.execute("DELETE FROM schema_migrations WHERE version = 'p009'")
