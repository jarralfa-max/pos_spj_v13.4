"""Nombres legibles de sucursal y usuario para las consultas de Activos (SDLC-ASSET-012).

Implementa ``AssetDisplayNamesPort``: sólo lectura, sin caché persistente. La
sucursal se muestra con el nombre de su perfil (Configuración → Empresa y
sucursales) o, sin perfil, con el de ``sucursales``.
"""

from __future__ import annotations

import sqlite3

from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase


class SqliteAssetDisplayNames(AssetsRepositoryBase):
    def _scalar(self, sql: str, params: tuple) -> str | None:
        try:
            row = self._conn.execute(sql, params).fetchone()
        except sqlite3.OperationalError:
            return None          # base reducida sin esa tabla: sin nombre, no un error
        value = row[0] if row else None
        return str(value) if value else None

    def branch_name(self, branch_id: str) -> str | None:
        return (self._scalar("SELECT name FROM branch_profiles WHERE branch_id=?", (branch_id,))
                or self._scalar("SELECT nombre FROM sucursales WHERE id=?", (branch_id,)))

    def user_name(self, user_id: str) -> str | None:
        return self._scalar("SELECT nombre FROM usuarios WHERE id=?", (user_id,))
