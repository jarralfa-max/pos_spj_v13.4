"""Shim de compatibilidad: el motor de migraciones vive en
`backend/infrastructure/db/migrations/engine.py` (SDLC-CORE-008, decisión del
responsable 2026-11-20). Registra las migraciones nuevas en la lista
`MIGRATIONS` de ESE archivo.

`import migrations.engine` y `from migrations import engine` siguen funcionando:
este módulo se reemplaza en `sys.modules` por el motor real, así que
`MIGRATIONS`, `up`, `up_postgresql`, `target_schema_version` y los internos
son el MISMO objeto (un `monkeypatch` sobre uno afecta al otro).
"""
import sys

from backend.infrastructure.db.migrations import engine as _engine

sys.modules[__name__] = _engine
