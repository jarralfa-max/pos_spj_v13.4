"""SalesOutboxRepository — persistence for the transactional outbox
(`sales_outbox`, created in SALES-4). Mirrors
backend/infrastructure/db/repositories/inventory/support_repositories.py's
`InventoryOutboxRepository` exactly.

The dispatcher is `backend/application/sales/integrations/wiring.py::
dispatch_sales_outbox`. Since SDLC-SALES-003 each failure counts an attempt
and keeps its last error, and after `MAX_ATTEMPTS` the event goes to
DEAD_LETTER (same rule as `cash_outbox`).
"""

from __future__ import annotations

from backend.infrastructure.db.repositories.sales.base import SalesRepositoryBase, now_iso
from backend.shared.ids import new_uuid


class SalesOutboxRepository(SalesRepositoryBase):
    def enqueue(self, *, event_id: str, event_name: str, payload_json: str,
                operation_id: str) -> None:
        self._execute(
            "INSERT INTO sales_outbox (id, event_id, event_name, payload_json,"
            " operation_id, status, created_at) VALUES (?,?,?,?,?, 'PENDING', ?)",
            (new_uuid(), event_id, event_name, payload_json, operation_id, now_iso()))

    def list_pending(self, limit: int = 100) -> list[dict]:
        return self._query(
            "SELECT id, event_id, event_name, payload_json, operation_id, created_at,"
            " attempt_count FROM sales_outbox WHERE status='PENDING'"
            " ORDER BY created_at, id LIMIT ?",
            (limit,))

    def get_by_event_id(self, event_id: str) -> dict | None:
        return self._query_one(
            "SELECT id, event_id, event_name, payload_json, operation_id, status"
            " FROM sales_outbox WHERE event_id=?", (event_id,))

    def mark_dispatched(self, outbox_id: str) -> None:
        self._execute(
            "UPDATE sales_outbox SET status='DISPATCHED', dispatched_at=?, last_error=NULL"
            " WHERE id=?", (now_iso(), outbox_id))

    def mark_attempt_failed(self, outbox_id: str, *, error: str, dead: bool) -> None:
        """SDLC-SALES-003: cuenta el intento y guarda el error; con `dead` el
        evento pasa a DEAD_LETTER y deja de reintentarse (sigue visible)."""
        self._execute(
            "UPDATE sales_outbox SET attempt_count=attempt_count+1, last_error=?,"
            " status=CASE WHEN ? THEN 'DEAD_LETTER' ELSE status END"
            " WHERE id=? AND status='PENDING'", (error[:500], 1 if dead else 0, outbox_id))

    def health(self, *, limit: int = 50) -> dict:
        """Pendientes, DEAD_LETTER y el detalle de estos últimos."""
        conteos = {r["status"]: int(r["n"]) for r in self._query(
            "SELECT status, COUNT(*) AS n FROM sales_outbox"
            " WHERE status IN ('PENDING','DEAD_LETTER') GROUP BY status", ())}
        muertos = self._query(
            "SELECT id, event_id, event_name, operation_id, attempt_count, last_error,"
            " created_at FROM sales_outbox WHERE status='DEAD_LETTER'"
            " ORDER BY created_at, id LIMIT ?", (limit,))
        return {"pending": conteos.get("PENDING", 0),
                "dead_letter": conteos.get("DEAD_LETTER", 0),
                "dead_letters": muertos}
