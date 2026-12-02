"""Respaldo y restauración del PostgreSQL central (ADR-007; SDLC-ARQ-HYB-003).

Se ejecuta EN el servidor central (lo programa `deploy/central/spj-central-backup.timer`):

    python scripts/central_backup.py backup --dir /var/backups/spj --keep 14
    python scripts/central_backup.py verify --file /var/backups/spj/spj_central-<fecha>.dump
    SPJ_RESTORE_PG_DSN=postgresql://.../spj_restaurada \\
        python scripts/central_backup.py restore --file /var/backups/spj/spj_central-<fecha>.dump

El origen sale de `SPJ_PG_DSN`; el destino de una restauración, de
`SPJ_RESTORE_PG_DSN` (una base nueva y vacía, distinta de la viva). Las cadenas
de conexión nunca van en la línea de comandos.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

RESTORE_DSN_ENV = "SPJ_RESTORE_PG_DSN"


def main(argv: list[str] | None = None) -> int:
    from backend.infrastructure.central.postgres_backup import BackupError, PostgresBackup
    from backend.infrastructure.db.database import DatabaseSettings

    parser = argparse.ArgumentParser(description="Respaldo del PostgreSQL central SPJ")
    parser.add_argument("command", choices=("backup", "verify", "restore"))
    parser.add_argument("--dir", type=Path, help="backup: carpeta de respaldos")
    parser.add_argument("--keep", type=int, default=14,
                        help="backup: respaldos que se conservan (por omisión 14)")
    parser.add_argument("--file", type=Path, help="verify/restore: archivo .dump")
    args = parser.parse_args(argv)

    respaldo = PostgresBackup(DatabaseSettings.postgresql_from_env().database_url)
    try:
        if args.command == "backup":
            if args.dir is None:
                parser.error("--dir es obligatorio")
            archivo = respaldo.backup(args.dir)
            respaldo.verify(archivo)
            borrados = respaldo.prune(args.dir, keep=args.keep)
            print(f"Respaldo: {archivo} ({archivo.stat().st_size} bytes);"
                  f" depurados: {len(borrados)}")
            return 0
        if args.file is None:
            parser.error("--file es obligatorio")
        if args.command == "verify":
            respaldo.verify(args.file)
            print(f"Respaldo legible: {args.file}")
            return 0
        destino = os.environ.get(RESTORE_DSN_ENV, "").strip()
        if not destino:
            parser.error(f"Falta {RESTORE_DSN_ENV}: la base destino (nueva y vacía)")
        respaldo.restore(args.file, target_dsn=destino)
        print(f"Restaurado {args.file}")
        return 0
    except BackupError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
