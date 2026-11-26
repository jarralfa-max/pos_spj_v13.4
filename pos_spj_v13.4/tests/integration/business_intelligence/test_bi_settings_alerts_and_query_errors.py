"""SDLC-BI-002 — ajustes y alertas de BI persistidos; un error de consulta no es un cero.

Antes:
- `BiSettingsService()` sin almacén caía a `_MemoryStore`: un umbral cambiado se
  perdía al construir la pantalla otra vez.
- Las reglas de alerta nacían con un UUID nuevo en cada evaluación, el motor no
  recibía `existing_alerts` y reconocer/resolver sólo cambiaba el objeto en memoria.
- Las consultas atrapaban el error SQL y devolvían `[]`/0, así que un KPI roto
  aparecía como $0.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.application.analytics.access import BiAccess
from backend.application.analytics.dto.bi_dashboard_dto import DashboardFilters
from backend.application.analytics.queries.bi_dashboard_query_service import (
    BiDashboardQueryService,
)
from backend.application.analytics.queries.bi_sales_query_service import BiSalesQueryService
from backend.application.analytics.services.bi_dashboard_service import BiDashboardService
from backend.application.analytics.services.bi_settings_service import (
    BiSettingsService,
    UpdateBiSettingsUseCase,
)
from backend.domain.analytics.exceptions import AnalyticsQueryError
from backend.shared.ids import new_uuid
from tests.integration import bi_seed as S


@pytest.fixture()
def conn():
    connection = S.fresh_db()
    yield connection
    connection.close()


def _actor(_conn) -> str:
    return new_uuid()


# ── Ajustes ────────────────────────────────────────────────────────────────

def test_un_umbral_cambiado_sobrevive_a_otra_instancia(conn):
    ok, msg = UpdateBiSettingsUseCase(can=lambda _code: True).execute(
        conn, actor_user_id=_actor(conn),
        changes={"threshold_merma_pct": "7.5", "forecast_window_days": 14})
    assert ok, msg
    otra = BiSettingsService.for_connection(conn)
    assert otra.get("threshold_merma_pct") == 7.5
    assert otra.get("forecast_window_days") == 14
    # el tablero, construido sin `settings`, lee el mismo valor persistido
    servicio = BiDashboardService.permissive_for_tests(BiDashboardQueryService(conn))
    assert servicio._settings.get("threshold_merma_pct") == 7.5


def test_sin_permiso_configurar_no_se_guarda(conn):
    ok, _msg = UpdateBiSettingsUseCase(can=lambda _code: False).execute(
        conn, actor_user_id=_actor(conn), changes={"threshold_merma_pct": "9"})
    assert not ok
    assert BiSettingsService.for_connection(conn).get("threshold_merma_pct") == 3.0


def test_sin_cambios_guardados_rigen_los_valores_de_omision(conn):
    assert BiSettingsService.for_connection(conn).all() == BiSettingsService().defaults


# ── Alertas ────────────────────────────────────────────────────────────────

class _DashboardConMermaAlta:
    """El tablero real necesita ventas sembradas; aquí sólo importa el KPI."""

    def build_dashboard(self, _filters):
        class _Payload:
            kpis = [{"key": "merma", "value": 13.0}, {"key": "margen", "value": 40.0}]
        return _Payload()


def _presenter(conn, actor=None):
    from frontend.desktop.modules.business_intelligence.presenters.alert_explorer_presenter import (  # noqa: E501
        AlertExplorerPresenter,
    )
    presenter = AlertExplorerPresenter(conn, actor_user_id=actor,
                                       access=BiAccess.permissive_for_tests())
    presenter._dashboard = _DashboardConMermaAlta()
    return presenter


def test_la_misma_alerta_no_reaparece_y_su_estado_persiste(conn):
    actor = new_uuid()
    primera = _presenter(conn, actor).evaluate_all()
    assert [a.alert_type.value for a in primera] == ["WASTE_SPIKE"]
    alerta = primera[0]
    segunda = _presenter(conn, actor).evaluate_all()
    assert [a.id for a in segunda] == [alerta.id], "la alerta se duplicó o cambió de id"
    assert alerta.rule_id == segunda[0].rule_id

    reconocida = _presenter(conn, actor).apply_transition(alerta, "acknowledge")
    assert reconocida.status.value == "ACKNOWLEDGED"
    tras_recargar = [a for a in _presenter(conn, actor).evaluate_all() if a.id == alerta.id]
    assert tras_recargar and tras_recargar[0].status.value == "ACKNOWLEDGED"
    assert tras_recargar[0].acknowledged_by == actor


def test_el_repositorio_guarda_y_lee_la_alerta(conn):
    from backend.application.analytical_alerting.services.alert_evaluation_service import (
        AlertEvaluationService,
    )
    from backend.domain.analytical_alerting.enums import (
        AlertSeverity,
        AlertType,
        Comparison,
    )
    servicio = AlertEvaluationService(conn)
    regla = servicio.rule(AlertType.WASTE_SPIKE, "merma", comparison=Comparison.GREATER_THAN,
                          threshold=Decimal("3"), severity=AlertSeverity.HIGH,
                          cooldown_minutes=1440)
    assert servicio.rule(AlertType.WASTE_SPIKE, "merma", comparison=Comparison.GREATER_THAN,
                         threshold=Decimal("3"), severity=AlertSeverity.HIGH,
                         cooldown_minutes=1440).id == regla.id
    ahora = datetime.now(timezone.utc)
    nueva = servicio.evaluate(rule=regla, metric_value=Decimal("13"), branch_id="ALL_BRANCHES",
                              target_id="merma", evidence={"k": "v"}, title="t", message="m",
                              now=ahora)
    assert nueva is not None
    # dentro del enfriamiento no se crea otra
    assert servicio.evaluate(rule=regla, metric_value=Decimal("14"), branch_id="ALL_BRANCHES",
                             target_id="merma", evidence={"k": "v"}, title="t", message="m",
                             now=ahora + timedelta(minutes=5)) is None
    assert [a.id for a in servicio.open_alerts()] == [nueva.id]


# ── Errores de consulta ────────────────────────────────────────────────────

def test_una_consulta_rota_es_un_error_y_no_un_cero():
    roto = sqlite3.connect(":memory:")  # sin tablas: toda consulta revienta
    with pytest.raises(AnalyticsQueryError):
        BiSalesQueryService(roto).sales_totals(DashboardFilters(preset="month").resolved())


def test_el_tablero_no_pinta_cero_si_la_consulta_falla():
    roto = sqlite3.connect(":memory:")
    servicio = BiDashboardService.permissive_for_tests(BiDashboardQueryService(roto))
    with pytest.raises(AnalyticsQueryError):
        servicio.build_dashboard(DashboardFilters(preset="month"))
