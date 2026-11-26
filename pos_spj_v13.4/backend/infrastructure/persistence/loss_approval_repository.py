"""SQLite adapter de la revisión/aprobación de mermas (SDLC-LOSS-001)."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from backend.domain.losses.exceptions import LossStateTransitionError
from backend.shared.ids import new_uuid


class LossApprovalRepository:
    def __init__(self, connection) -> None:
        self.connection = connection
        self._db = connection

    @contextmanager
    def transaction(self):
        """Una sola transacción para aprobar + descargar + valuar: los servicios
        anidados abren sus propios SAVEPOINT dentro de éste."""
        self._db.execute("SAVEPOINT loss001_decision")
        try:
            yield
            self._db.execute("RELEASE SAVEPOINT loss001_decision")
        except Exception:
            self._db.execute("ROLLBACK TO SAVEPOINT loss001_decision")
            self._db.execute("RELEASE SAVEPOINT loss001_decision")
            raise
        self._db.commit()

    def find_processed(self, operation_id: str):
        row = self._db.execute(
            "SELECT result_entity_id,result_json FROM loss_processed_operations"
            " WHERE operation_id=?", (operation_id,)).fetchone()
        return (str(row[0]), str(json.loads(row[1])["status"])) if row else None

    def get_case(self, case_id: str):
        row = self._db.execute(
            "SELECT id,branch_id,warehouse_id,status,reported_by_user_id,"
            "requires_inventory_posting,currency_code FROM loss_cases WHERE id=?",
            (case_id,)).fetchone()
        if not row:
            return None
        case = dict(zip(("id", "branch_id", "warehouse_id", "status", "reported_by_user_id",
                         "requires_inventory_posting", "currency_code"), row))
        case["requires_inventory_posting"] = bool(case["requires_inventory_posting"])
        return case

    def lines(self, case_id: str) -> list[dict]:
        return [{"id": str(r[0]), "product_id": str(r[1]), "quantity": Decimal(str(r[2])),
                 "weight": Decimal(str(r[3])), "unit": str(r[4])}
                for r in self._db.execute(
                    "SELECT id,product_id,quantity,weight,unit FROM loss_lines"
                    " WHERE loss_case_id=? ORDER BY created_at,id", (case_id,))]

    def stock_on_hand(self, product_id: str, branch_id: str, warehouse_id: str, *,
                      by_weight: bool) -> Decimal:
        """Existencia disponible del producto en el almacén (cantidad o peso)."""
        column = "weight" if by_weight else "quantity"
        try:
            rows = self._db.execute(
                f"SELECT {column} FROM inventory_balances WHERE product_id=? AND branch_id=?"
                " AND warehouse_id=? AND inventory_status='AVAILABLE'",
                (product_id, branch_id, warehouse_id)).fetchall()
        except Exception:  # base sin inventario canónico
            return Decimal("0")
        return sum((Decimal(str(r[0] or "0")) for r in rows), Decimal("0"))

    def pending_cases(self, branch_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT lc.id,lc.status,lc.reported_by_user_id,lc.occurred_at,c.display_name,"
            "COALESCE(r.display_name,''),lc.notes,"
            "(SELECT group_concat(COALESCE(p.name,l.product_id) || ' ' ||"
            "  CASE WHEN CAST(l.quantity AS NUMERIC) <> 0 THEN l.quantity || ' ' || l.unit"
            "  ELSE l.weight || ' kg' END, '; ')"
            "  FROM loss_lines l LEFT JOIN products p ON p.id=l.product_id"
            "  WHERE l.loss_case_id=lc.id)"
            " FROM loss_cases lc JOIN loss_classifications c ON c.id=lc.classification_id"
            " LEFT JOIN loss_reasons r ON r.id=lc.reason_id"
            " WHERE lc.branch_id=? AND lc.status IN ('SUBMITTED','UNDER_REVIEW')"
            " ORDER BY lc.occurred_at", (branch_id,)).fetchall()
        return [dict(zip(("id", "status", "reported_by_user_id", "occurred_at",
                          "classification", "reason", "notes", "lines"), r)) for r in rows]

    def record_approval(self, case, *, operation_id, actor_user_id, permission_code,
                        value_reference, approval_limit, reason, event) -> None:
        now = self._now()
        changed = self._db.execute(
            "UPDATE loss_cases SET status='APPROVED',approved_by_user_id=?,approved_at=?,"
            "reviewed_by_user_id=COALESCE(reviewed_by_user_id,?),"
            "reviewed_at=COALESCE(reviewed_at,?),updated_at=?,version=version+1"
            " WHERE id=? AND status IN ('SUBMITTED','UNDER_REVIEW')",
            (actor_user_id, now, actor_user_id, now, now, case["id"])).rowcount
        if changed != 1:
            raise LossStateTransitionError("El expediente cambió durante la aprobación")
        self._db.execute(
            "INSERT INTO loss_approvals (id,loss_case_id,operation_id,requested_by_user_id,"
            "authorized_by_user_id,permission_code,decision,value_reference,approval_limit,"
            "reason,decided_at) VALUES (?,?,?,?,?,?,'APPROVED',?,?,?,?)",
            (new_uuid(), case["id"], operation_id, case["reported_by_user_id"], actor_user_id,
             permission_code, str(value_reference), str(approval_limit), reason, now))
        self._audit(case, operation_id, actor_user_id, "APPROVED", reason, now)
        self._outbox(case["id"], operation_id, event, now)

    def record_rejection(self, case, *, operation_id, actor_user_id, reason, event) -> None:
        now = self._now()
        changed = self._db.execute(
            "UPDATE loss_cases SET status='REJECTED',reviewed_by_user_id=?,reviewed_at=?,"
            "updated_at=?,version=version+1 WHERE id=? AND status IN ('SUBMITTED','UNDER_REVIEW')",
            (actor_user_id, now, now, case["id"])).rowcount
        if changed != 1:
            raise LossStateTransitionError("El expediente cambió durante el rechazo")
        self._audit(case, operation_id, actor_user_id, "REJECTED", reason, now)
        self._outbox(case["id"], operation_id, event, now)
        self.record_result(operation_id, case["id"], "REJECT_LOSS_CASE", "REJECTED")

    def record_result(self, operation_id, case_id, operation_type, status) -> None:
        self._db.execute(
            "INSERT INTO loss_processed_operations (operation_id,operation_type,"
            "result_entity_id,result_json,processed_at) VALUES (?,?,?,?,?)",
            (operation_id, operation_type, case_id, json.dumps({"status": status}),
             self._now()))

    def _audit(self, case, operation_id, actor_user_id, action, reason, now) -> None:
        self._db.execute(
            "INSERT INTO loss_audit_log (id,loss_case_id,operation_id,actor_user_id,branch_id,"
            "warehouse_id,action,reason,occurred_at,correlation_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (new_uuid(), case["id"], operation_id, actor_user_id, case["branch_id"],
             case["warehouse_id"], action, reason, now, operation_id))

    def _outbox(self, case_id, operation_id, event, now) -> None:
        self._db.execute(
            "INSERT INTO loss_outbox (id,event_id,event_name,aggregate_id,operation_id,"
            "correlation_id,payload_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (new_uuid(), event["event_id"], event["event_name"], case_id, operation_id,
             event["event_id"], json.dumps(event, ensure_ascii=False, sort_keys=True), now))

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()
