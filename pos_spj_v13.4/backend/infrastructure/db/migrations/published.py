"""Migraciones del carril SQLite ya PUBLICADAS (SDLC-CORE-004, decisión 2026-12-09).

«Publicada» = registrada en `engine.MIGRATIONS` en el commit de la última
etiqueta `v*` (la que dispara la publicación de `windows-release.yml`). Se guarda
aquí, versionado, para que la guardia no dependa de git en CI.

Regla (`tests/architecture/test_migrations_above_published.py`): toda versión
registrada que NO esté publicada debe ser MAYOR que la máxima publicada. Una
estación sólo compara el máximo (`backend/shared/schema_versions.py`,
`eligibility.py`); una migración nueva numerada por debajo de lo ya liberado la
recibirían igual (el motor decide por la lista de aplicadas), pero la versión de
esquema no la distinguiría.

Cómo se actualiza al liberar (lo hace el responsable, ANTES de etiquetar):

    cd pos_spj_v13.4
    python scripts/release/record_published_migrations.py vX.Y.Z
    git commit -am "release: migraciones publicadas en vX.Y.Z"
    git tag vX.Y.Z            # sobre ESE commit

Así la etiqueta contiene su propio registro y en ella publicado == registrado.

Estado al 2026-12-09: no existe ninguna etiqueta `v*` (`git tag -l 'v*'` vacío;
local y `origin`), es decir, nunca se ha liberado: el conjunto publicado está
vacío y la guardia todavía no restringe nada.
"""
from __future__ import annotations

from typing import Iterable

from backend.shared.schema_versions import is_station_migration_id

# --- inicio: lo reescribe scripts/release/record_published_migrations.py ---
PUBLISHED_TAG: str | None = None
PUBLISHED_VERSIONS: frozenset[str] = frozenset()
# --- fin ---


def below_published(registered: Iterable[str], published: Iterable[str]) -> list[str]:
    """Versiones registradas, no publicadas, con número <= máxima publicada.

    Sólo el carril SQLite (ids numéricos); el carril PostgreSQL (`p001`…) no
    cuenta. Sin nada publicado no hay máximo y no hay violaciones.
    """
    published_ids = {str(v) for v in published if is_station_migration_id(v)}
    if not published_ids:
        return []
    top = max(int(v) for v in published_ids)
    return sorted((str(v) for v in registered
                   if is_station_migration_id(v) and str(v) not in published_ids
                   and int(v) <= top), key=int)
