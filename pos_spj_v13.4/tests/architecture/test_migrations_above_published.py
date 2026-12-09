"""Toda migración nueva va por encima de la última PUBLICADA (SDLC-CORE-004, 2026-12-09).

Con lotes paralelos la numeración tiene huecos (486, 490, 495… llegan después
que 505-507) y una estación sólo compara la versión máxima. Se acepta mientras
lo nuevo nunca quede por debajo de lo ya liberado. «Publicado» vive versionado
en `backend/infrastructure/db/migrations/published.py`; lo actualiza el
responsable al etiquetar con `scripts/release/record_published_migrations.py`.
"""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
import shutil

import pytest

from backend.infrastructure.db.migrations import published
from backend.infrastructure.db.migrations.published import below_published
from migrations.engine import MIGRATIONS, PG_MIGRATIONS

PKG = Path(__file__).resolve().parents[2]


def test_no_registered_migration_is_numbered_at_or_below_the_last_release():
    registered = [m.version for m in MIGRATIONS]
    violations = below_published(registered, published.PUBLISHED_VERSIONS)
    assert not violations, (
        f"migraciones nuevas con número <= {max(map(int, published.PUBLISHED_VERSIONS))} "
        f"(máxima publicada en {published.PUBLISHED_TAG}): {violations}. Renumérelas por "
        "encima; las estaciones sólo comparan la versión máxima.")


def test_tag_and_published_set_go_together():
    assert (published.PUBLISHED_TAG is None) == (not published.PUBLISHED_VERSIONS)


def test_the_rule_rejects_a_parallel_lot_numbered_below_the_release():
    released = {"000", "480", "505", "506", "507"}
    assert below_published(released | {"486", "490", "525"}, released) == ["486", "490"]
    assert below_published(released | {"508", "525", "p009"}, released) == []
    # Lo ya publicado nunca es violación, aunque haya huecos por debajo del máximo.
    assert below_published(released, released) == []
    # Nunca liberado: no hay máximo.
    assert below_published({"001", "486"}, set()) == []
    # El carril PostgreSQL no cuenta ni como publicado ni como registrado.
    assert below_published({"p001", "100"}, {"p002", "200"}) == ["100"]


def _load_recorder():
    spec = importlib.util.spec_from_file_location(
        "record_published_migrations", PKG / "scripts" / "release" / "record_published_migrations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _constants(path: Path) -> dict:
    out = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out[node.target.id] = node.value
    tag = ast.literal_eval(out["PUBLISHED_TAG"])
    call = out["PUBLISHED_VERSIONS"]
    versions = set(ast.literal_eval(call.args[0])) if call.args else set()
    return {"tag": tag, "versions": versions}


def test_the_release_recorder_writes_what_the_engine_registers(tmp_path):
    copy = tmp_path / "published.py"
    shutil.copy(PKG / "backend" / "infrastructure" / "db" / "migrations" / "published.py", copy)
    recorder = _load_recorder()

    recorder.record("v13.5.0", [m.version for m in MIGRATIONS + PG_MIGRATIONS], path=copy)

    written = _constants(copy)
    assert written["tag"] == "v13.5.0"
    assert written["versions"] == {m.version for m in MIGRATIONS if m.version.isdigit()}
    # En la etiqueta, publicado == registrado: la guardia pasa.
    assert below_published([m.version for m in MIGRATIONS], written["versions"]) == []
    # Y al liberar de nuevo se reemplaza, no se acumula.
    recorder.record("v13.5.1", ["000", "001"], path=copy)
    assert _constants(copy) == {"tag": "v13.5.1", "versions": {"000", "001"}}


def test_the_recorder_refuses_a_name_that_is_not_a_release_tag(tmp_path):
    copy = tmp_path / "published.py"
    shutil.copy(PKG / "backend" / "infrastructure" / "db" / "migrations" / "published.py", copy)
    with pytest.raises(SystemExit):
        _load_recorder().record("backup-v2.0", ["000"], path=copy)
