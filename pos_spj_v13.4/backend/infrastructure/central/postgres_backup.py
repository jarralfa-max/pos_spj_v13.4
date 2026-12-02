"""Respaldo y restauración del PostgreSQL central (ADR-007; SDLC-ARQ-HYB-003).

`pg_dump` en formato personalizado (`--format=custom`), con nombre
`<base>-<AAAAMMDDTHHMMSSZ>.dump`, escrito primero como `.partial` y renombrado
sólo si el archivo es un respaldo legible: un respaldo a medias nunca parece
bueno. La restauración va SIEMPRE a una base explícita (`target_dsn`), verifica
el archivo antes (`pg_restore --list`) y corre en una sola transacción: si falla,
la base destino queda como estaba.

La contraseña nunca viaja en la línea de comandos (la vería cualquiera con `ps`):
se separa de la cadena de conexión y va en `PGPASSWORD`, sólo para ese proceso.

Pendiente (ADR-007, fuera de este cambio): cifrado del archivo y copia fuera de la
VM. El temporizador de `deploy/central/` deja los respaldos en el disco del
servidor; el operador decide el destino externo.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Sequence
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

Runner = Callable[[Sequence[str], Mapping[str, str]], None]

_MAGIC = b"PGDMP"


class BackupError(RuntimeError):
    """El respaldo o la restauración no se completó."""


def split_dsn_secret(dsn: str) -> tuple[str, str | None]:
    """(cadena sin contraseña, contraseña) de una URL `postgresql://`."""
    partes = urlsplit(dsn)
    clave = unquote(partes.password) if partes.password is not None else None
    consulta = parse_qsl(partes.query, keep_blank_values=True)
    resto = [(k, v) for k, v in consulta if k != "password"]
    if clave is None:
        clave = next((v for k, v in consulta if k == "password"), None)
    servidor = partes.hostname or ""
    if ":" in servidor:
        servidor = f"[{servidor}]"
    if partes.port:
        servidor = f"{servidor}:{partes.port}"
    usuario = f"{partes.username}@" if partes.username else ""
    return urlunsplit((partes.scheme, usuario + servidor, partes.path, urlencode(resto),
                       partes.fragment)), clave


def _database_name(dsn: str) -> str:
    return urlsplit(dsn).path.lstrip("/") or "spj_central"


def _subprocess_runner(argv: Sequence[str], env: Mapping[str, str]) -> None:
    resultado = subprocess.run(list(argv), env={**os.environ, **env}, capture_output=True,
                               text=True, check=False)
    if resultado.returncode != 0:
        raise BackupError(f"{argv[0]} terminó con código {resultado.returncode}: "
                          f"{(resultado.stderr or '').strip()[:2000]}")


class PostgresBackup:
    def __init__(self, dsn: str, *, runner: Runner | None = None,
                 pg_dump: str = "pg_dump", pg_restore: str = "pg_restore") -> None:
        self._dsn = dsn
        self._run = runner or _subprocess_runner
        self._pg_dump = pg_dump
        self._pg_restore = pg_restore

    @property
    def database(self) -> str:
        return _database_name(self._dsn)

    @staticmethod
    def _env(clave: str | None) -> dict[str, str]:
        return {"PGPASSWORD": clave} if clave else {}

    def backup(self, directory: Path, *, stamp: str | None = None) -> Path:
        carpeta = Path(directory)
        carpeta.mkdir(parents=True, exist_ok=True)
        marca = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        final = carpeta / f"{self.database}-{marca}.dump"
        parcial = final.with_name(final.name + ".partial")
        sin_clave, clave = split_dsn_secret(self._dsn)
        try:
            self._run([self._pg_dump, "--format=custom", "--file", str(parcial),
                       "--dbname", sin_clave], self._env(clave))
            with parcial.open("rb") as archivo:
                if archivo.read(len(_MAGIC)) != _MAGIC:
                    raise BackupError("El archivo generado no es un respaldo de pg_dump")
            parcial.replace(final)
        finally:
            if parcial.exists():
                parcial.unlink()
        return final

    def verify(self, archive: Path) -> None:
        """Falla si `pg_restore` no puede leer el índice del archivo."""
        self._run([self._pg_restore, "--list", str(archive)], {})

    def restore(self, archive: Path, *, target_dsn: str) -> None:
        if not Path(archive).is_file():
            raise BackupError(f"No existe el respaldo {archive}")
        destino, clave = split_dsn_secret(target_dsn)
        if destino == split_dsn_secret(self._dsn)[0]:
            raise BackupError("La restauración va a una base distinta de la de origen")
        self.verify(archive)
        self._run([self._pg_restore, "--exit-on-error", "--single-transaction", "--no-owner",
                   "--dbname", destino, str(archive)], self._env(clave))

    def prune(self, directory: Path, *, keep: int) -> list[Path]:
        """Borra los respaldos más viejos de esta base; conserva los `keep` últimos."""
        if keep < 1:
            raise ValueError("Se conserva al menos un respaldo")
        respaldos = sorted(Path(directory).glob(f"{self.database}-*.dump"))
        viejos = respaldos[:-keep]
        for archivo in viejos:
            archivo.unlink()
        return viejos


__all__ = ["BackupError", "PostgresBackup", "split_dsn_secret"]
