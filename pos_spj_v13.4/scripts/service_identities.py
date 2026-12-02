"""Llaves de identidades de servicio (SDLC-WA-009), desde la consola del ERP.

    python scripts/service_identities.py issue  --service whatsapp-channel --db <ruta.db>
    python scripts/service_identities.py revoke-key --kid <kid> --db <ruta.db>
    python scripts/service_identities.py revoke --service whatsapp-channel --db <ruta.db>

`issue` imprime el `kid` y el secreto UNA sola vez: cárguelos en la instancia
WHATSAPP de Integraciones (`erp_api_key_id` y la credencial `wa_erp_api_key`).
Para rotar: `issue` otra llave, cambie el canal a la nueva y `revoke-key` la vieja.
"""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv: list[str] | None = None) -> int:
    from backend.security.secrets.default_secret_store import build_default_secret_store
    from backend.security.service_identity import (
        ServiceIdentityAdmin,
        SqliteServiceIdentityRepository,
    )

    parser = argparse.ArgumentParser(description="Identidades de servicio del ERP")
    parser.add_argument("command", choices=("issue", "revoke-key", "revoke"))
    parser.add_argument("--service", default="whatsapp-channel")
    parser.add_argument("--kid")
    parser.add_argument("--db", required=True)
    args = parser.parse_args(argv)

    conexion = sqlite3.connect(args.db)
    try:
        admin = ServiceIdentityAdmin(SqliteServiceIdentityRepository(conexion),
                                     build_default_secret_store())
        actor = f"consola:{getpass.getuser()}"
        if args.command == "issue":
            kid, secreto = admin.issue_key(args.service, actor=actor)
            print(f"kid: {kid}\nsecreto: {secreto}")
        elif args.command == "revoke-key":
            if not args.kid:
                parser.error("--kid es obligatorio")
            print("revocada" if admin.revoke_key(args.kid, actor=actor) else "no existe")
        else:
            admin.revoke_identity(args.service, actor=actor)
            print("identidad revocada")
    finally:
        conexion.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
