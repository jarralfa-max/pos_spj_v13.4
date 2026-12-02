"""Inbox de notificaciones de proveedores de pago (SDLC-PAY-010, migración 461).

SQL parametrizado. `add` devuelve False si la notificación ya estaba
(`UNIQUE(provider, notification_id)`): un reenvío no se procesa dos veces.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from backend.shared.ids import new_uuid

STATUSES = ("RECEIVED", "PROCESSED", "IGNORED", "DEAD")


class ProviderEventRepository:
    def __init__(self, connection: Any) -> None:
        self._conn = connection

    def add(self, *, provider: str, notification_id: str, request_id: str | None, topic: str,
            action: str | None, resource_id: str, payload_json: str, received_at: str,
            status: str = "RECEIVED", last_error: str | None = None) -> tuple[bool, str]:
        event_id = new_uuid()
        try:
            self._conn.execute(
                "INSERT INTO payment_provider_events (id, provider, notification_id, request_id,"
                " topic, action, resource_id, signature_valid, payload_json, status, attempts,"
                " next_attempt_at, last_error, received_at, processed_at)"
                " VALUES (?,?,?,?,?,?,?,1,?,?,0,?,?,?,NULL)",
                (event_id, provider, notification_id, request_id, topic, action, resource_id,
                 payload_json, status, received_at if status == "RECEIVED" else None,
                 last_error, received_at))
        except sqlite3.IntegrityError:
            row = self._conn.execute(
                "SELECT id FROM payment_provider_events WHERE provider=? AND notification_id=?",
                (provider, notification_id)).fetchone()
            if row is None:
                raise
            return False, row[0]
        return True, event_id

    def due(self, *, now: str, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, provider, topic, resource_id, attempts FROM payment_provider_events"
            " WHERE status='RECEIVED' AND (next_attempt_at IS NULL OR next_attempt_at<=?)"
            " ORDER BY received_at, id LIMIT ?", (now, int(limit))).fetchall()
        return [dict(zip(("id", "provider", "topic", "resource_id", "attempts"), tuple(r)))
                for r in rows]

    def finish(self, event_id: str, *, status: str, now: str,
               last_error: str | None = None) -> None:
        self._conn.execute(
            "UPDATE payment_provider_events SET status=?, processed_at=?, last_error=?,"
            " next_attempt_at=NULL WHERE id=?", (status, now, last_error, event_id))

    def retry_later(self, event_id: str, *, attempts: int, next_attempt_at: str,
                    last_error: str) -> None:
        self._conn.execute(
            "UPDATE payment_provider_events SET attempts=?, next_attempt_at=?, last_error=?"
            " WHERE id=?", (attempts, next_attempt_at, last_error, event_id))

    def dead(self, event_id: str, *, attempts: int, now: str, last_error: str) -> None:
        self._conn.execute(
            "UPDATE payment_provider_events SET status='DEAD', attempts=?, processed_at=?,"
            " last_error=?, next_attempt_at=NULL WHERE id=?",
            (attempts, now, last_error, event_id))

    def counts(self) -> dict[str, int]:
        found = dict(self._conn.execute(
            "SELECT status, COUNT(*) FROM payment_provider_events GROUP BY status").fetchall())
        return {status: int(found.get(status, 0)) for status in STATUSES}
