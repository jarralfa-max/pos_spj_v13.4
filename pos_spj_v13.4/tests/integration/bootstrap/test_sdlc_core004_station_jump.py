"""SDLC-CORE-004 (decisión 2026-12-09) — una estación puede saltar a la versión máxima.

Con lotes paralelos el registro trae huecos (p. ej. 486, 490, 495 llegan DESPUÉS
que 505-507). La versión de esquema de una estación es el máximo
(`backend/shared/schema_versions.py`) y el actualizador sólo compara ese máximo
(`backend/domain/software_distribution/eligibility.py`). Se acepta, con dos
condiciones que se fijan aquí:

(a) el motor decide por la LISTA de aplicadas (`schema_migrations`), una por una y
    en el orden del registro, que es numérico
    (`tests/architecture/test_standalone_migrations_registered.py`): una base
    en 507 sin 486/490/495 recibe esas tres;
(b) antes de correr pendientes sobre una base con datos hay un respaldo
    verificado (`PreMigrationBackupStep`), también cuando el máximo ya estaba
    aplicado y sólo faltan intermedias.

La tercera condición (numeración por encima de lo publicado) vive en
`tests/architecture/test_migrations_above_published.py`.
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import types

import pytest

from backend.bootstrap.bootstrap_context import BootstrapContext
from backend.bootstrap.desktop_application_bootstrapper import DesktopApplicationBootstrapper
from backend.bootstrap.run_database_bootstrap import database_bootstrap_steps
from backend.bootstrap.default_steps import default_bootstrap_steps
from backend.bootstrap.steps.database_integrity_step import DatabaseIntegrityStep
from backend.bootstrap.steps.database_migration_step import DatabaseMigrationStep
from backend.bootstrap.steps.pre_migration_backup_step import PreMigrationBackupStep
from backend.bootstrap.steps.schema_compatibility_step import SchemaCompatibilityStep
from backend.shared.schema_versions import station_schema_version
import migrations.engine as engine

REGISTRY = ("480", "486", "490", "495", "505", "506", "507", "525")
ALREADY_APPLIED = ("480", "505", "506", "507")  # lotes 25/29 sí, 26/27/28 no
PENDING = ("486", "490", "495", "525")


def _station(path: Path) -> Path:
    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE sales (id TEXT PRIMARY KEY, total TEXT)")
    connection.executemany("INSERT INTO sales VALUES (?, ?)",
                           [(f"s-{i}", "10.00") for i in range(5)])
    connection.execute("CREATE TABLE schema_migrations (version TEXT NOT NULL PRIMARY KEY, "
                       "executed_at TEXT DEFAULT (datetime('now')))")
    connection.executemany("INSERT INTO schema_migrations(version) VALUES (?)",
                           [(v,) for v in ALREADY_APPLIED])
    connection.commit()
    connection.close()
    return path


def _versions(path: Path) -> set[str]:
    connection = sqlite3.connect(str(path))
    try:
        return {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}
    finally:
        connection.close()


@pytest.fixture
def parallel_lots(monkeypatch, tmp_path):
    """Registro con huecos de lotes paralelos; cada migración deja su huella y
    anota si en ese momento ya existía el respaldo previo."""
    trace: list[tuple[str, bool]] = []
    backups = tmp_path / "backups"

    def make(version):
        def run(connection):
            connection.execute("CREATE TABLE IF NOT EXISTS applied_by (version TEXT)")
            connection.execute("INSERT INTO applied_by VALUES (?)", (version,))
            trace.append((version, any(backups.glob("*pre-migration-*.db"))))
        return run

    registry = []
    for version in REGISTRY:
        name = f"migrations.fake_core004_{version}"
        module = types.ModuleType(name)
        module.run = make(version)
        monkeypatch.setitem(sys.modules, name, module)
        registry.append(engine._Migration(version, name))
    monkeypatch.setattr(engine, "MIGRATIONS", registry)
    return trace, backups


def test_engine_applies_every_missing_version_in_order_not_only_above_the_max(
        tmp_path, parallel_lots):
    trace, _ = parallel_lots
    database = _station(tmp_path / "spj.db")
    # El máximo ya está aplicado: comparar sólo el máximo diría «al día».
    assert station_schema_version(ALREADY_APPLIED) == 507

    connection = sqlite3.connect(str(database))
    engine.up(connection)
    connection.close()

    assert [v for v, _ in trace] == list(PENDING)
    assert _versions(database) == set(REGISTRY)

    connection = sqlite3.connect(str(database))
    engine.up(connection)  # segunda corrida: nada pendiente, nada se repite
    assert [row[0] for row in connection.execute("SELECT version FROM applied_by")] == list(PENDING)
    connection.close()
    assert [v for v, _ in trace] == list(PENDING)


def test_pending_intermediate_versions_are_backed_up_before_the_first_one_runs(
        tmp_path, parallel_lots):
    trace, backups = parallel_lots
    database = _station(tmp_path / "spj.db")
    context = BootstrapContext(db_path=database, backups_dir=backups)

    # Los mismos pasos, en el mismo orden, que `database_bootstrap_steps()` hasta migrar.
    result = DesktopApplicationBootstrapper([
        DatabaseIntegrityStep(), SchemaCompatibilityStep(), PreMigrationBackupStep(),
        DatabaseMigrationStep()]).bootstrap(context)
    context.conn.close()

    assert result.success, result.failed_step()
    assert trace and all(backed_up for _, backed_up in trace), trace
    backup = context.pre_migration_backup
    assert backup is not None and backup.parent == backups
    # El respaldo es la base ANTES de migrar: sin ninguna de las intermedias.
    assert _versions(backup) == set(ALREADY_APPLIED)
    assert _versions(database) == set(REGISTRY)


@pytest.mark.parametrize("steps", [database_bootstrap_steps, default_bootstrap_steps])
def test_every_start_sequence_backs_up_right_before_migrating(steps):
    names = [type(step).__name__ for step in steps()]
    assert names.index("PreMigrationBackupStep") + 1 == names.index("DatabaseMigrationStep")
    assert names.index("SchemaCompatibilityStep") < names.index("PreMigrationBackupStep")
