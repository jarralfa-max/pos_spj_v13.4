"""SDLC-ARQ-HYB-004 — el código de estación nunca habla directo con PostgreSQL.

`requisitos-arquitectura.md` §2.E: las estaciones (escritorio, API local,
microservicio WhatsApp) hablan con el servidor central por su API; sólo el central
usa psycopg y `SPJ_PG_DSN`. Hasta ahora era convención: esta guardia falla si
código fuera del lado central importa un controlador de PostgreSQL o usa la
configuración PostgreSQL (`SPJ_PG_DSN`, `DatabaseSettings.postgresql*`,
`up_postgresql`, los repositorios `Postgres*` del central).

El lado central permitido es la lista cerrada `CENTRAL`; agregar una ruta exige
revisión. `tests/` no se revisa (las pruebas del central usan PostgreSQL real).
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]          # pos_spj_v13.4/
REPO = RAIZ.parent                                    # raíz con whatsapp_service/

#: Rutas del SERVIDOR CENTRAL (o la definición compartida de la configuración).
CENTRAL = (
    "backend/api/central_app.py",
    "backend/infrastructure/central/",
    "backend/infrastructure/db/database.py",              # define el carril; no lo usa la estación
    "backend/infrastructure/db/migrations/engine.py",     # define up_postgresql (carril central)
    "migrations/engine.py",                               # shim del motor oficial
    "migrations/pg/",
    "scripts/central_stations.py",
    "scripts/central_backup.py",
)

_OMITIR = {".venv", "venv", "__pycache__", ".git", "node_modules", ".claude", "tests",
           "build", "dist", ".test_tmp"}
#: Sólo se analiza (AST) lo que contiene alguna de estas pistas: así la guardia
#: recorre miles de archivos en segundos.
_PISTAS = ("psycopg", "asyncpg", "pg8000", "PG_DSN", "POSTGRES_DSN", "postgresql", "PG_MIGRATIONS",
           "PostgresCentral", "__import__")
_MODULOS_PG = ("psycopg", "psycopg2", "psycopg_pool", "asyncpg", "pg8000")
_NOMBRES_PG = {"SPJ_PG_DSN", "POSTGRES_DSN_ENV", "postgresql_from_env", "up_postgresql",
               "_postgresql_factory", "PostgresCentralInboxRepository",
               "PostgresCentralProjectionRepository", "PG_MIGRATIONS"}


def _es_pg(modulo: str | None) -> bool:
    return bool(modulo) and modulo.split(".")[0] in _MODULOS_PG


def violations_in_source(source: str) -> list[str]:
    """Lo que en este código fuente sería hablar directo con PostgreSQL."""
    hallazgos = []
    for nodo in ast.walk(ast.parse(source)):
        if isinstance(nodo, ast.Import):
            hallazgos += [f"import {a.name}" for a in nodo.names if _es_pg(a.name)]
        elif isinstance(nodo, ast.ImportFrom):
            if _es_pg(nodo.module):
                hallazgos.append(f"from {nodo.module} import …")
            hallazgos += [f"importa {a.name}" for a in nodo.names if a.name in _NOMBRES_PG]
        elif isinstance(nodo, ast.Name) and nodo.id in _NOMBRES_PG:
            hallazgos.append(f"usa {nodo.id}")
        elif isinstance(nodo, ast.Attribute) and (
                nodo.attr in _NOMBRES_PG or (
                    nodo.attr in ("postgresql", "postgresql_from_env")
                    and isinstance(nodo.value, ast.Name)
                    and nodo.value.id == "DatabaseSettings")):
            hallazgos.append(f"usa .{nodo.attr}")
        elif isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and (
                "SPJ_PG_DSN" in nodo.value and len(nodo.value) < 80):
            hallazgos.append("lee SPJ_PG_DSN")
        elif isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and (
                nodo.func.id == "__import__" and nodo.args
                and isinstance(nodo.args[0], ast.Constant)
                and _es_pg(str(nodo.args[0].value))):
            hallazgos.append(f"__import__({nodo.args[0].value!r})")
    return hallazgos


def _archivos_de_estacion():
    for base, etiqueta in ((RAIZ, ""), (REPO / "whatsapp_service", "whatsapp_service/")):
        if not base.is_dir():
            continue
        for carpeta, subcarpetas, archivos in os.walk(base):
            subcarpetas[:] = [d for d in subcarpetas if d not in _OMITIR]
            for nombre in archivos:
                if not nombre.endswith(".py"):
                    continue
                ruta = Path(carpeta) / nombre
                relativa = etiqueta + ruta.relative_to(base).as_posix()
                if not etiqueta and relativa.startswith(CENTRAL):
                    continue
                yield relativa, ruta


def test_station_code_never_imports_a_postgresql_driver_or_its_config():
    infracciones = []
    for relativa, ruta in _archivos_de_estacion():
        try:
            fuente = ruta.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            fuente = ruta.read_text(encoding="latin-1")
        if not any(pista in fuente for pista in _PISTAS):
            continue
        try:
            hallazgos = violations_in_source(fuente)
        except SyntaxError:
            continue   # la guardia de sintaxis es otra
        infracciones += [f"{relativa}: {h}" for h in hallazgos]
    assert not infracciones, (
        "Código de estación hablando directo con PostgreSQL (§2.E; sólo el central):\n  "
        + "\n  ".join(sorted(infracciones)))


def test_the_guard_catches_each_way_in():
    casos = {
        "import psycopg": "import psycopg",
        "from psycopg import sql": "from psycopg",
        "import psycopg2.extras": "import psycopg2.extras",
        "import os\nos.environ['SPJ_PG_DSN']": "lee SPJ_PG_DSN",
        "from backend.infrastructure.db.database import POSTGRES_DSN_ENV": "POSTGRES_DSN_ENV",
        "DatabaseSettings.postgresql('postgresql://x')": ".postgresql",
        "DatabaseSettings.postgresql_from_env()": ".postgresql_from_env",
        "from migrations.engine import up_postgresql": "up_postgresql",
        "__import__('psycopg')": "__import__",
    }
    for fuente, esperado in casos.items():
        hallazgos = violations_in_source(fuente)
        assert any(esperado in h for h in hallazgos), (fuente, hallazgos)
    assert violations_in_source("import sqlite3\nDatabaseSettings.sqlite(paths)") == []


def test_the_central_allowlist_only_names_existing_paths():
    for ruta in CENTRAL:
        assert (RAIZ / ruta).exists(), ruta
