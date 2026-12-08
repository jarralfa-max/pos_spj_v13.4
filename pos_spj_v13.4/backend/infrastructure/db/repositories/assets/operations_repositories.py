"""Auditoría, outbox e idempotencia de Activos (SDLC-ASSET-011, migración 495).

- ``SqliteAssetAuditLog``: una fila por mutación con los campos de §86.
- ``SqliteAssetOutboxRepository``: implementa ``OutboxRepositoryPort``; el
  despachador marca DISPATCHED, FAILED o DEAD_LETTER (con su último error).
- ``SqliteAssetProcessedOperations``: §88, una operación se aplica una vez.
- ``SqliteAssetProcessedEvents``: implementa ``ProcessedEventRepositoryPort``.

Nunca confirman: la transacción es de ``AssetsUnitOfWork``, salvo las marcas
del despachador, que corren fuera de cualquier operación.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from backend.domain.assets.exceptions import DuplicateOperationError
from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase
from backend.shared.ids import new_uuid


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class SqliteAssetAuditLog(AssetsRepositoryBase):
    def record(self, *, entity_type: str, entity_id: str, action: str, user_id: str,
               operation_id: str, correlation_id: str | None = None,
               asset_id: str | None = None, authorized_by_user_id: str | None = None,
               before: dict | None = None, after: dict | None = None, reason: str = "",
               branch_id: str | None = None, location_id: str | None = None,
               workstation_id: str | None = None) -> str:
        audit_id = new_uuid()
        self._execute(
            "INSERT INTO asset_audit_log (id, asset_id, entity_type, entity_id, action, user_id,"
            " authorized_by_user_id, operation_id, before_json, after_json, reason, branch_id,"
            " location_id, workstation_id, correlation_id, occurred_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (audit_id, asset_id, entity_type, entity_id, action, user_id,
             authorized_by_user_id, operation_id, _json(before), _json(after), reason or "",
             branch_id, location_id, workstation_id, correlation_id or operation_id, _now()))
        return audit_id

    def list_for_entity(self, entity_type: str, entity_id: str) -> list[dict]:
        return self._query(
            "SELECT * FROM asset_audit_log WHERE entity_type=? AND entity_id=?"
            " ORDER BY occurred_at, rowid", (entity_type, entity_id))

    def list_for_asset(self, asset_id: str) -> list[dict]:
        return self._query(
            "SELECT * FROM asset_audit_log WHERE asset_id=? ORDER BY occurred_at, rowid",
            (asset_id,))


class SqliteAssetOutboxRepository(AssetsRepositoryBase):
    def enqueue_event(self, payload: dict) -> str:
        """Encola un sobre canónico (``build_event_payload``) en la transacción en curso."""
        outbox_id = new_uuid()
        self._execute(
            "INSERT INTO asset_outbox (id, event_id, event_name, entity_id, operation_id,"
            " payload_json, created_at) VALUES (?,?,?,?,?,?,?)",
            (outbox_id, payload["event_id"], payload["event_name"], payload["entity_id"],
             payload["operation_id"], json.dumps(payload, ensure_ascii=False, default=str),
             _now()))
        return outbox_id

    # OutboxRepositoryPort
    def enqueue(self, event_id: str, event_name: str, payload_json: str,
                operation_id: str) -> None:
        payload = json.loads(payload_json)
        self._execute(
            "INSERT INTO asset_outbox (id, event_id, event_name, entity_id, operation_id,"
            " payload_json, created_at) VALUES (?,?,?,?,?,?,?)",
            (new_uuid(), event_id, event_name, payload.get("entity_id") or operation_id,
             operation_id, payload_json, _now()))

    def list_pending(self, limit: int = 100) -> list[dict]:
        return self.deliverable(max_attempts=10 ** 6, limit=limit)

    def deliverable(self, *, max_attempts: int, limit: int) -> list[dict]:
        rows = self._query(
            "SELECT id, event_name, payload_json, attempt_count FROM asset_outbox"
            " WHERE status IN ('PENDING','FAILED') AND attempt_count < ?"
            " ORDER BY created_at, rowid LIMIT ?", (max_attempts, limit))
        return [{"id": r["id"], "event_name": r["event_name"],
                 "payload_json": r["payload_json"], "attempts": r["attempt_count"]}
                for r in rows]

    def mark_dispatched(self, outbox_id: str) -> None:
        self._execute("UPDATE asset_outbox SET status='DISPATCHED', dispatched_at=?,"
                      " last_error=NULL WHERE id=?", (_now(), outbox_id))
        self._conn.commit()

    def mark_failed(self, outbox_id: str, error: str, *, dead: bool) -> None:
        self._execute(
            "UPDATE asset_outbox SET status=?, attempt_count=attempt_count+1, last_error=?"
            " WHERE id=?", ("DEAD_LETTER" if dead else "FAILED", error[:500], outbox_id))
        self._conn.commit()


class SqliteAssetProcessedOperations(AssetsRepositoryBase):
    def get(self, operation_id: str) -> dict | None:
        return self._query_one(
            "SELECT operation_id, operation_type, entity_id, user_id, processed_at"
            " FROM asset_processed_operations WHERE operation_id=?", (operation_id,))

    def record(self, operation_id: str, operation_type: str, entity_id: str,
               user_id: str) -> None:
        try:
            self._execute(
                "INSERT INTO asset_processed_operations (operation_id, operation_type,"
                " entity_id, user_id, processed_at) VALUES (?,?,?,?,?)",
                (operation_id, operation_type, entity_id, user_id, _now()))
        except sqlite3.IntegrityError as exc:
            raise DuplicateOperationError("La operación ya se aplicó") from exc


class SqliteAssetProcessedEvents(AssetsRepositoryBase):
    def was_processed(self, event_id: str) -> bool:
        return self._query_one("SELECT 1 AS hay FROM asset_processed_events WHERE event_id=?",
                               (event_id,)) is not None

    def mark_processed(self, event_id: str, event_name: str, operation_id: str) -> None:
        self._execute(
            "INSERT OR IGNORE INTO asset_processed_events (event_id, event_name, operation_id,"
            " processed_at) VALUES (?,?,?,?)", (event_id, event_name, operation_id, _now()))
