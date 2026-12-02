"""Base común de los repositorios de Activos. Los repositorios nunca confirman:
la transacción es de ``AssetsUnitOfWork`` (o del llamador)."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from backend.domain.assets.exceptions import DuplicateOperationError


class AssetsRepositoryBase:
    def __init__(self, connection: Any) -> None:
        self._conn = connection

    def _query(self, sql: str, params: tuple = ()) -> list[dict]:
        cursor = self._conn.execute(sql, params)
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def _query_one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self._query(sql, params)
        return rows[0] if rows else None

    def _execute(self, sql: str, params: tuple = ()):
        return self._conn.execute(sql, params)

    def _insert(self, sql: str, params: tuple, duplicate_error: type[Exception],
                what: str) -> None:
        """INSERT que traduce las restricciones UNIQUE de §88 a errores de dominio."""
        try:
            self._conn.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            message = str(exc)
            if "UNIQUE" not in message:
                raise
            if "operation_id" in message:
                raise DuplicateOperationError(
                    f"La operación ya se aplicó ({what})") from exc
            raise duplicate_error(f"{what} duplicado: {message}") from exc


def to_iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def from_iso(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None
