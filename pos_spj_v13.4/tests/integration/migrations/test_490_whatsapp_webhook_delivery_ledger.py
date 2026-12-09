"""Migración 490 (SDLC-WA-010): registro de entregas y rechazos de los webhooks.

Con el motor oficial sobre bases temporales: una nueva (todas las migraciones) y
una que corrió la 442 ANTES de que el canal tuviera el registro (se simula
quitando las dos tablas) y luego recibe la 490. Ambas quedan con el mismo
esquema, `integrity_check` ok y la segunda corrida no ejecuta nada. Nunca sobre
un `.db` real.
"""

from __future__ import annotations

import importlib
import sqlite3

import pytest

engine = importlib.import_module("migrations.engine")

TABLAS = ("whatsapp_webhook_deliveries", "whatsapp_webhook_rejections")


def _schema(conn) -> dict:
    out = {}
    for tabla in TABLAS:
        out[tabla] = [tuple(r[1:6]) for r in conn.execute(f"PRAGMA table_info({tabla})")]
        out[tabla + ":indices"] = sorted(r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=?", (tabla,)))
    return out


@pytest.fixture
def fresh(tmp_path):
    conn = sqlite3.connect(tmp_path / "nueva.sqlite")
    engine.up(conn)
    yield conn
    conn.close()


def test_fresh_database_has_the_ledger_and_the_channel_validates(fresh):
    from migrations.whatsapp_runtime import validate_channel_schema

    esquema = _schema(fresh)
    assert [c[0] for c in esquema["whatsapp_webhook_deliveries"]] == [
        "id", "provider", "payload_sha256", "provider_event_id", "received_at"]
    assert [c[0] for c in esquema["whatsapp_webhook_rejections"]] == [
        "id", "provider", "reason", "client_host", "payload_sha256", "provider_event_id",
        "received_at"]
    validate_channel_schema(fresh)
    assert fresh.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    antes = fresh.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    engine.up(fresh)
    assert fresh.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == antes
    assert fresh.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='490'"
                         ).fetchone()[0] == 1


def test_database_before_490_receives_the_ledger_identically(fresh, tmp_path, monkeypatch):
    from migrations.whatsapp_runtime import validate_channel_schema

    vieja = sqlite3.connect(tmp_path / "antes_490.sqlite")
    monkeypatch.setattr(engine, "MIGRATIONS", [m for m in engine.MIGRATIONS if m.version != "490"])
    engine.up(vieja)
    for tabla in TABLAS:  # la 442 anterior no las creaba
        vieja.execute(f"DROP TABLE {tabla}")
    vieja.commit()
    with pytest.raises(RuntimeError, match="whatsapp_webhook_deliveries"):
        validate_channel_schema(vieja)
    monkeypatch.undo()
    engine.up(vieja)
    assert _schema(vieja) == _schema(fresh)
    validate_channel_schema(vieja)
    assert vieja.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    vieja.close()


def test_run_twice_is_a_no_op(fresh):
    mod = importlib.import_module("migrations.standalone.490_whatsapp_webhook_delivery_ledger")
    antes = _schema(fresh)
    mod.run(fresh)
    mod.run(fresh)
    assert _schema(fresh) == antes
