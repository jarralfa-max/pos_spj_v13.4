"""Persistencia de reglas y alertas analíticas (SDLC-BI-002, migración 419).

Las reglas guardan sólo su identidad estable (tipo + métrica → UUIDv7); el
umbral, la severidad y el enfriamiento siguen saliendo de los parámetros de BI
cada vez que se evalúa. Las alertas se guardan con su ciclo de vida completo.
"""

from __future__ import annotations

import json
from datetime import datetime

from backend.domain.analytical_alerting.enums import AlertSeverity, AlertStatus, AlertType
from backend.domain.analytical_alerting.value_objects.alert import AnalyticalAlert
from backend.shared.ids import new_uuid

_COLUMNS = ("id, rule_id, alert_type, severity, title, message, branch_id, target_id, "
            "evidence_json, fingerprint, status, created_at, acknowledged_by, "
            "acknowledged_at, resolved_by, resolved_at, reason")


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def _dt(raw) -> datetime | None:
    return datetime.fromisoformat(raw) if raw else None


def _row_to_alert(row) -> AnalyticalAlert:
    return AnalyticalAlert(
        id=row[0], rule_id=row[1], alert_type=AlertType(row[2]),
        severity=AlertSeverity(row[3]), title=row[4], message=row[5], branch_id=row[6],
        target_id=row[7], evidence=json.loads(row[8]), fingerprint=row[9],
        status=AlertStatus(row[10]), created_at=_dt(row[11]), acknowledged_by=row[12],
        acknowledged_at=_dt(row[13]), resolved_by=row[14], resolved_at=_dt(row[15]),
        reason=row[16])


class SqliteAnalyticalAlertRepository:
    def __init__(self, connection) -> None:
        self._conn = connection

    def rule_id(self, alert_type: AlertType, metric_key: str, *, now: datetime) -> str:
        """El id estable de la regla; lo crea la primera vez."""
        row = self._conn.execute(
            "SELECT id FROM analytical_alert_rules WHERE alert_type=? AND metric_key=?",
            (alert_type.value, metric_key)).fetchone()
        if row is not None:
            return row[0]
        rule_id = new_uuid()
        self._conn.execute(
            "INSERT INTO analytical_alert_rules (id, alert_type, metric_key, created_at) "
            "VALUES (?,?,?,?)", (rule_id, alert_type.value, metric_key, now.isoformat()))
        return rule_id

    def save(self, alert: AnalyticalAlert, *, now: datetime) -> None:
        self._conn.execute(
            f"INSERT INTO analytical_alerts ({_COLUMNS}, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, "
            "acknowledged_by=excluded.acknowledged_by, "
            "acknowledged_at=excluded.acknowledged_at, resolved_by=excluded.resolved_by, "
            "resolved_at=excluded.resolved_at, reason=excluded.reason, "
            "updated_at=excluded.updated_at",
            (alert.id, alert.rule_id, alert.alert_type.value, alert.severity.value,
             alert.title, alert.message, alert.branch_id, alert.target_id,
             json.dumps(alert.evidence, sort_keys=True), alert.fingerprint,
             alert.status.value, _iso(alert.created_at), alert.acknowledged_by,
             _iso(alert.acknowledged_at), alert.resolved_by, _iso(alert.resolved_at),
             alert.reason, now.isoformat()))

    def get(self, alert_id: str) -> AnalyticalAlert | None:
        row = self._conn.execute(
            f"SELECT {_COLUMNS} FROM analytical_alerts WHERE id=?", (alert_id,)).fetchone()
        return _row_to_alert(row) if row is not None else None

    def by_fingerprint_since(self, fingerprint: str, since: datetime) -> tuple[AnalyticalAlert, ...]:
        rows = self._conn.execute(
            f"SELECT {_COLUMNS} FROM analytical_alerts WHERE fingerprint=? AND created_at>=? "
            "ORDER BY created_at", (fingerprint, since.isoformat())).fetchall()
        return tuple(_row_to_alert(r) for r in rows)

    def not_terminal(self, *, branch_ids: tuple[str, ...] | None = None,
                     limit: int = 200) -> list[AnalyticalAlert]:
        sql = (f"SELECT {_COLUMNS} FROM analytical_alerts "
               "WHERE status IN ('OPEN','ACKNOWLEDGED','IN_PROGRESS')")
        params: list = []
        if branch_ids is not None:
            if not branch_ids:
                return []
            sql += f" AND branch_id IN ({','.join('?' * len(branch_ids))})"
            params.extend(branch_ids)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(int(limit))
        return [_row_to_alert(r) for r in self._conn.execute(sql, params).fetchall()]
