"""Migración 525 (SDLC-PRICE-001): revisiones de una línea de precio.

Con el motor oficial sobre bases temporales: una nueva y una migrada hasta la
485 (con una lista activa y su precio) que luego recibe la 525. Ambas quedan con
el mismo esquema, el precio existente no cambia y la segunda corrida no ejecuta
nada. Nunca sobre un `.db` real.
"""

from __future__ import annotations

import importlib
import sqlite3

import pytest

engine = importlib.import_module("migrations.engine")


def _schema(conn) -> dict:
    tabla = [tuple(r[1:6]) for r in conn.execute("PRAGMA table_info(product_price_revision)")]
    indices = sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND tbl_name='product_price_revision' AND name NOT LIKE 'sqlite_%'"))
    return {"tabla": tabla, "indices": indices}


@pytest.fixture
def fresh(tmp_path):
    conn = sqlite3.connect(tmp_path / "nueva.sqlite")
    engine.up(conn)
    yield conn
    conn.close()


def test_fresh_database_has_the_revision_table(fresh):
    columnas = [c[0] for c in _schema(fresh)["tabla"]]
    for col in ("product_price_id", "sale_price", "min_price", "effective_from",
                "effective_to", "reason", "created_by_user_id", "approved_by_user_id"):
        assert col in columnas
    assert "idx_product_price_revision_line" in _schema(fresh)["indices"]
    assert fresh.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='525'"
                         ).fetchone()[0] == 1


def test_database_before_525_receives_it_without_touching_prices(fresh, tmp_path,
                                                                  monkeypatch):
    vieja = sqlite3.connect(tmp_path / "hasta_485.sqlite")
    monkeypatch.setattr(engine, "MIGRATIONS",
                        [m for m in engine.MIGRATIONS if m.version != "525"])
    engine.up(vieja)
    # Ojo: las migraciones anteriores que re-ejecutan `create_pricing_schema`
    # (149, 259…) ya crean la tabla, porque el DDL vive en ese módulo; la 525
    # la garantiza para bases que no pasen por ellas de nuevo.
    vieja.execute("INSERT INTO price_list (id, code, name, kind, status) "
                  "VALUES ('01900000-0000-7000-8000-0000000000a1','MAY-X','Mayoreo','CUSTOMER','ACTIVE')")
    vieja.execute("INSERT INTO product_price (id, price_list_id, product_id, sale_price) "
                  "VALUES ('01900000-0000-7000-8000-0000000000a2',"
                  "'01900000-0000-7000-8000-0000000000a1','p1','100')")
    vieja.commit()
    monkeypatch.undo()
    engine.up(vieja)
    assert _schema(vieja) == _schema(fresh)
    assert vieja.execute("SELECT sale_price FROM product_price WHERE id="
                         "'01900000-0000-7000-8000-0000000000a2'").fetchone() == ("100",)
    assert vieja.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    antes = vieja.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    engine.up(vieja)
    assert vieja.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == antes
    vieja.close()
