"""WA-1 / S6 (Crítica): `wa_event_log` debe recibir el `id` (UUIDv7,
REGLA CERO) en cada INSERT.

Antes de esta corrección, `WAEventEmitter.emit()` y
`POSNotifier._insert_wa_event()` nunca proveían `id`, así que el INSERT
fallaba sistemáticamente contra el esquema real de la migración 050
(`id TEXT NOT NULL PRIMARY KEY`, sin default SQL) — silenciado por un
`except Exception: pass` desnudo (emit()) o `logger.debug` invisible
(_insert_wa_event()). El audit trail de eventos WhatsApp no se persistía en
producción sin que nada lo señalara, violando CLAUDE.md regla 12.

Este archivo crea `wa_event_log` con la migración real del canal
(`migrations/whatsapp_runtime.py::migrate_channel_schema`, SDLC-WA-048) y verifica que ambos puntos de inserción
efectivamente escriben una fila con un id UUIDv7 válido, y que un fallo real
de inserción se propaga en vez de silenciarse.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ERP_ROOT = Path(__file__).resolve().parents[2] / "pos_spj_v13.4"
if str(ERP_ROOT) not in sys.path:
    sys.path.insert(0, str(ERP_ROOT))
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from whatsapp_service.erp.events import WAEventEmitter
from whatsapp_service.erp.pos_notifier import POSNotifier


def _migrated_db(tmp_path, name: str = "wa_events.db") -> sqlite3.Connection:
    """`wa_event_log` con el esquema real: la migración del canal que corre el
    motor del ERP (SDLC-WA-048: antes era una copia a mano del CREATE)."""
    from migrations.whatsapp_runtime import migrate_channel_schema

    conn = sqlite3.connect(str(tmp_path / name))
    migrate_channel_schema(conn)
    return conn


def _assert_valid_id(row_id) -> None:
    assert isinstance(row_id, str) and row_id
    try:
        from backend.shared.ids import is_uuidv7
        assert is_uuidv7(row_id)
    except ImportError:
        import uuid
        uuid.UUID(row_id)  # al menos forma de UUID válida


def test_emit_inserts_row_with_valid_uuidv7_id(tmp_path):
    conn = _migrated_db(tmp_path)
    emitter = WAEventEmitter(db_conn=conn)

    emitter.emit("WA_TEST_EVENT", {"foo": "bar"}, sucursal_id=1, prioridad=10)

    rows = conn.execute(
        "SELECT id, event_type FROM wa_event_log WHERE event_type='WA_TEST_EVENT'"
    ).fetchall()
    assert len(rows) == 1
    row_id, event_type = rows[0]
    assert event_type == "WA_TEST_EVENT"
    _assert_valid_id(row_id)


def test_emit_propagates_insert_failure_instead_of_swallowing_it(tmp_path):
    """El emisor ya no se traga el fallo: quien emite se entera de que el
    evento no quedó en el diario (contrato actual de `WAEventEmitter`)."""
    import pytest

    conn = _migrated_db(tmp_path)
    emitter = WAEventEmitter(db_conn=conn)
    conn.close()  # Fuerza que el INSERT falle

    with pytest.raises(sqlite3.ProgrammingError):
        emitter.emit("WA_TEST_EVENT_FAIL", {"foo": "bar"})


def test_validate_tables_reads_the_migrated_schema_and_never_creates_it(tmp_path):
    """SDLC-WA-016: el microservicio no hace DDL; valida la tabla que crea la
    migración del ERP y falla si no existe."""
    import pytest

    fresh = sqlite3.connect(str(tmp_path / "fresh.db"))
    with pytest.raises(sqlite3.OperationalError):
        WAEventEmitter(db_conn=fresh).validate_tables()
    assert fresh.execute(
        "SELECT name FROM sqlite_master WHERE name='wa_event_log'").fetchone() is None

    conn = _migrated_db(tmp_path)
    WAEventEmitter(db_conn=conn).validate_tables()
    cols = {r[1]: r for r in conn.execute("PRAGMA table_info(wa_event_log)").fetchall()}
    assert cols["id"][2].upper() == "TEXT"
    assert cols["id"][5] == 1  # pk
    assert cols["sucursal_id"][2].upper() == "TEXT"


def test_pos_notifier_insert_wa_event_includes_valid_id(tmp_path):
    conn = _migrated_db(tmp_path, "pos_notifier.db")
    notifier = POSNotifier(conn)

    notifier._insert_wa_event("TEST_EVENT", {"a": 1}, sucursal_id=1, prioridad=50)

    row = conn.execute(
        "SELECT id FROM wa_event_log WHERE event_type='TEST_EVENT'"
    ).fetchone()
    assert row is not None
    _assert_valid_id(row[0])
