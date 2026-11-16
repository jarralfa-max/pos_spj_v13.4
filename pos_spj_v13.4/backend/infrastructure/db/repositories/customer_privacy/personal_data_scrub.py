"""SDLC-CRM-002 — utilería común de los borradores de datos personales.

Cada contexto tiene su propio borrador (``personal_data_eraser.py`` en su
paquete de repositorios); todos usan esta función para no repetir la tolerancia
al esquema: una instalación vieja puede no tener la tabla o la columna, y eso no
debe impedir anonimizar lo demás. Sólo ``UPDATE`` parametrizado; nunca borra
filas (la operación y la contabilidad conservan su historia).
"""

from __future__ import annotations


def table_columns(connection, table: str) -> set[str]:
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                          (table,)).fetchone() is None:
        return set()
    return {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}


def scrub(connection, table: str, values: dict, where_column: str,
          keys: tuple[str, ...] | list[str]) -> int:
    """``UPDATE table SET <values> WHERE where_column IN keys``; ignora las
    columnas que la tabla no tenga. Devuelve las filas tocadas."""
    keys = tuple(k for k in keys if k)
    columns = table_columns(connection, table)
    if not keys or where_column not in columns:
        return 0
    present = {col: val for col, val in values.items() if col in columns}
    if not present:
        return 0
    assignments = ", ".join(f'"{col}"=?' for col in present)
    marks = ",".join("?" for _ in keys)
    cursor = connection.execute(
        f'UPDATE "{table}" SET {assignments} WHERE "{where_column}" IN ({marks})',
        (*present.values(), *keys))
    return max(cursor.rowcount or 0, 0)


def select_ids(connection, table: str, id_column: str, where_column: str,
               keys: tuple[str, ...] | list[str], *, extra_where: str = "") -> tuple[str, ...]:
    keys = tuple(k for k in keys if k)
    columns = table_columns(connection, table)
    if not keys or where_column not in columns or id_column not in columns:
        return ()
    marks = ",".join("?" for _ in keys)
    return tuple(row[0] for row in connection.execute(
        f'SELECT "{id_column}" FROM "{table}" WHERE "{where_column}" IN ({marks}){extra_where}',
        keys))
