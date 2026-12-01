"""SDLC-BI-003 — un solo motor de pronóstico.

Antes el tablero ejecutivo proyectaba la semana con un promedio móvil propio
(`BiForecastQueryService`, ingreso en float) y la página de Pronóstico usaba
`DemandPlanningService` (modelos + backtest): dos números distintos para lo
mismo. Ahora el tablero pide el pronóstico al mismo servicio.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.application.analytics.dto.bi_dashboard_dto import DashboardFilters
from backend.application.analytics.queries.bi_forecast_query_service import (
    BiForecastQueryService,
)
from backend.application.forecasting.services.demand_planning_factory import (
    build_demand_planning_service,
)
from backend.infrastructure.db.schema.forecasting_schema import create_forecasting_schema
from backend.shared.ids import new_uuid


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ventas (id TEXT PRIMARY KEY, estado TEXT, fecha TEXT, "
              "sucursal_id TEXT, total REAL)")
    c.execute("CREATE TABLE detalles_venta (id TEXT PRIMARY KEY, venta_id TEXT, "
              "producto_id TEXT, cantidad REAL)")
    create_forecasting_schema(c)
    yield c
    c.close()


def _seed_trend(conn, *, branch_id, days):
    """Ingreso que crece día con día: un promedio móvil y SES no coinciden."""
    hoy = date.today()
    for i in range(days):
        day = hoy - timedelta(days=days - i)
        conn.execute("INSERT INTO ventas (id, estado, fecha, sucursal_id, total) "
                     "VALUES (?,?,?,?,?)",
                     (new_uuid(), "completada", f"{day.isoformat()} 10:00:00", branch_id,
                      100 + 5 * i))
    conn.commit()


def test_el_tablero_usa_el_mismo_motor_que_la_pagina_de_pronostico(conn):
    _seed_trend(conn, branch_id="b1", days=120)
    filtros = DashboardFilters(preset="month", branch_id="b1").resolved()

    tablero = BiForecastQueryService(conn).next_week_prediction(filtros)

    _run, result = build_demand_planning_service(conn).forecast_daily_revenue(
        branch_id="b1", horizon_days=7, as_of=date.today())
    esperado = sum((p.point_forecast for p in result.points), Decimal("0"))
    assert Decimal(str(tablero["value"])) == esperado.quantize(Decimal("0.01"))
    assert tablero["disponible"] is True


def test_la_serie_del_grafico_sale_del_mismo_pronostico(conn):
    _seed_trend(conn, branch_id="b1", days=120)
    filtros = DashboardFilters(preset="month", branch_id="b1").resolved()
    serie = BiForecastQueryService(conn).forecast_series(filtros, dias=7)
    _run, result = build_demand_planning_service(conn).forecast_daily_revenue(
        branch_id="b1", horizon_days=7, as_of=date.today())
    pronostico = [v for v in serie["pronostico"] if v is not None]
    assert pronostico == [float(p.point_forecast.quantize(Decimal("0.01")))
                          for p in result.points]


def test_sin_historial_suficiente_lo_dice_en_vez_de_inventar_un_numero(conn):
    from backend.domain.forecasting.exceptions import InsufficientHistoryError

    class _SinHistorial:
        def forecast_daily_revenue(self, **_kwargs):
            raise InsufficientHistoryError("se necesitan 14 días de historial")

    filtros = DashboardFilters(preset="month", branch_id="b1").resolved()
    tablero = BiForecastQueryService(conn, planner=_SinHistorial()).next_week_prediction(filtros)
    assert tablero["disponible"] is False
    assert "14 días" in tablero["motivo"]
