"""AlertEvaluationService (SDLC-BI-002) — evalúa y persiste alertas analíticas.

Orquesta `AnalyticalAlertEngine` con la persistencia de la migración 419:

* la regla conserva un id estable por (tipo, métrica);
* el motor recibe las alertas previas del mismo fingerprint dentro del
  enfriamiento, así que la misma alerta no reaparece en cada evaluación;
* una transición (reconocer, resolver, descartar) se guarda con su actor.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from backend.application.analytical_alerting.services.alert_engine import AnalyticalAlertEngine
from backend.domain.analytical_alerting.enums import AlertSeverity, AlertType, Comparison
from backend.domain.analytical_alerting.services.fingerprint import build_fingerprint
from backend.domain.analytical_alerting.value_objects.alert import AnalyticalAlert
from backend.domain.analytical_alerting.value_objects.alert_rule import AnalyticalAlertRule
from backend.infrastructure.db.repositories.analytical_alerting.sqlite_analytical_alert_repository import (  # noqa: E501
    SqliteAnalyticalAlertRepository,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AlertEvaluationService:
    def __init__(self, connection, *, engine: AnalyticalAlertEngine | None = None) -> None:
        self._conn = connection
        self._repo = SqliteAnalyticalAlertRepository(connection)
        self._engine = engine or AnalyticalAlertEngine()

    def rule(self, alert_type: AlertType, metric_key: str, *, comparison: Comparison,
             threshold: Decimal, severity: AlertSeverity,
             cooldown_minutes: int) -> AnalyticalAlertRule:
        rule_id = self._repo.rule_id(alert_type, metric_key, now=_now())
        self._conn.commit()
        return AnalyticalAlertRule(
            id=rule_id, alert_type=alert_type, metric_key=metric_key, comparison=comparison,
            threshold=threshold, severity=severity, cooldown_minutes=cooldown_minutes)

    def evaluate(self, *, rule: AnalyticalAlertRule, metric_value: Decimal, branch_id: str,
                 target_id: str, evidence: dict[str, str], title: str, message: str,
                 now: datetime) -> AnalyticalAlert | None:
        """La alerta NUEVA, o None si no cruza el umbral o el enfriamiento la suprime."""
        fingerprint = build_fingerprint(rule.alert_type, branch_id, target_id)
        since = now - timedelta(minutes=max(rule.cooldown_minutes, 0))
        existing = self._repo.by_fingerprint_since(fingerprint, since)
        alert = self._engine.evaluate(
            rule=rule, metric_value=metric_value, branch_id=branch_id, target_id=target_id,
            evidence=evidence, title=title, message=message, now=now,
            existing_alerts=existing)
        if alert is not None:
            self._repo.save(alert, now=now)
            self._conn.commit()
        return alert

    def open_alerts(self, *, branch_ids: tuple[str, ...] | None = None) -> list[AnalyticalAlert]:
        """Las alertas que siguen vivas (abiertas, reconocidas o en progreso)."""
        return self._repo.not_terminal(branch_ids=branch_ids)

    def save_transition(self, alert: AnalyticalAlert) -> AnalyticalAlert:
        self._repo.save(alert, now=_now())
        self._conn.commit()
        return alert
