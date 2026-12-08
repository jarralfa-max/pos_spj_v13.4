"""Migración 527 (SDLC-ARQ-IDEM-005): CHECK de `sales.status` por trigger.

Dos bases temporales (nunca un `.db` real):

* una nueva con el motor oficial completo: la 527 queda registrada y los
  triggers existen;
* una con el esquema de Ventas SIN los triggers y una venta guardada, que recibe
  la 527: la venta queda intacta, un estado inexistente se rechaza y
  re-ejecutarla no cambia nada.
"""

from __future__ import annotations

import importlib
import sqlite3

import pytest

engine = importlib.import_module("migrations.engine")
m527 = importlib.import_module("migrations.standalone.527_sales_status_check")

_TRIGGERS = ("trg_sales_status_check_insert", "trg_sales_status_check_update")


def _triggers(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}


def test_base_nueva_registra_la_527_con_los_triggers(tmp_path):
    nueva = sqlite3.connect(tmp_path / "nueva.sqlite")
    engine.up(nueva)
    assert set(_TRIGGERS) <= _triggers(nueva)
    assert nueva.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='527'"
                         ).fetchone()[0] == 1
    nueva.close()


def test_base_anterior_recibe_el_check_sin_tocar_ventas(tmp_path):
    from backend.infrastructure.db.schema.sales_schema import create_sales_schema

    vieja = sqlite3.connect(tmp_path / "anterior.sqlite")
    create_sales_schema(vieja)
    for nombre in _TRIGGERS:          # forma de antes del ítem
        vieja.execute(f"DROP TRIGGER {nombre}")
    vieja.execute("INSERT INTO sales (id, branch_id, cashier_user_id, operation_id, status,"
                  " created_at) VALUES ('01900000-0000-7000-8000-0000000000c1',"
                  " '01900000-0000-7000-8000-0000000000c2','01900000-0000-7000-8000-0000000000c3',"
                  " '01900000-0000-7000-8000-0000000000c4','COMPLETED','x')")
    vieja.commit()
    assert not set(_TRIGGERS) & _triggers(vieja)
    m527.run(vieja)
    assert set(_TRIGGERS) <= _triggers(vieja)
    assert vieja.execute("SELECT status FROM sales").fetchone() == ("COMPLETED",)
    with pytest.raises(sqlite3.IntegrityError):
        vieja.execute("UPDATE sales SET status='COMPLETADA'")
    m527.run(vieja)
    assert vieja.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    vieja.close()
