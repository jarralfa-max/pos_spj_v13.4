"""Migración 485 (SDLC-SYNC-006): outbox de seguridad y marca del inventario inicial.

Con el motor oficial sobre bases temporales: una nueva (todas las migraciones)
y una migrada hasta la 484 que luego recibe la 485. Ambas quedan con el mismo
esquema, `foreign_key_check` vacío, `integrity_check` ok y la segunda corrida
no ejecuta nada. Nunca sobre un `.db` real.
"""

from __future__ import annotations

import importlib
import sqlite3

import pytest

engine = importlib.import_module("migrations.engine")


def _schema(conn) -> dict:
    tabla = [tuple(r[1:6]) for r in conn.execute("PRAGMA table_info(security_outbox)")]
    estaciones = [r[1] for r in conn.execute("PRAGMA table_info(replication_stations)")]
    indices = sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='security_outbox'"
        " AND name NOT LIKE 'sqlite_%'"))
    return {"security_outbox": tabla, "baseline_col": "security_baseline_at" in estaciones,
            "indices": indices}


def _healthy(conn) -> None:
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.fixture
def fresh(tmp_path):
    conn = sqlite3.connect(tmp_path / "nueva.sqlite")
    engine.up(conn)
    yield conn
    conn.close()


def test_fresh_database_has_the_outbox_and_the_column(fresh):
    esquema = _schema(fresh)
    columnas = [c[0] for c in esquema["security_outbox"]]
    assert columnas == ["id", "event_name", "aggregate_type", "entity_id", "payload_json",
                        "operation_id", "created_at", "status"]
    assert esquema["baseline_col"] is True
    assert "ix_security_outbox_created" in esquema["indices"]
    _healthy(fresh)
    antes = fresh.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    engine.up(fresh)
    assert fresh.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == antes
    assert fresh.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='485'"
                         ).fetchone()[0] == 1


def test_database_migrated_to_484_receives_485_identically(fresh, tmp_path, monkeypatch):
    vieja = sqlite3.connect(tmp_path / "hasta_484.sqlite")
    hasta = [m for m in engine.MIGRATIONS if m.version != "485"]
    monkeypatch.setattr(engine, "MIGRATIONS", hasta)
    engine.up(vieja)
    assert "security_outbox" not in {r[0] for r in vieja.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    # Una estación con datos antes de la 485: la columna nueva queda nula.
    vieja.execute("INSERT INTO replication_stations (id, branch_id, created_at, updated_at)"
                  " VALUES ('01900000-0000-7000-8000-0000000000f1', 'b', 'x', 'x')")
    vieja.commit()
    monkeypatch.undo()
    engine.up(vieja)
    assert _schema(vieja) == _schema(fresh)
    assert vieja.execute("SELECT security_baseline_at FROM replication_stations").fetchone() == (
        None,)
    _healthy(vieja)
    antes = vieja.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    engine.up(vieja)
    assert vieja.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == antes
    vieja.close()


def test_run_twice_is_a_no_op(fresh):
    mod = importlib.import_module("migrations.standalone.485_security_outbox")
    antes = _schema(fresh)
    mod.run(fresh)
    mod.run(fresh)
    assert _schema(fresh) == antes
