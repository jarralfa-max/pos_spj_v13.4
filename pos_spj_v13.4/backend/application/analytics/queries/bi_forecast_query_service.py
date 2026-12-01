"""Read-only BI query service for the revenue forecast of the executive dashboard.

SDLC-BI-003: UN solo motor de pronóstico. Antes este servicio calculaba un
promedio móvil propio sobre el ingreso en float, y la página de Pronóstico usaba
`DemandPlanningService` (modelo + backtest + intervalo): dos números distintos
para la misma semana. Ahora el tablero pide la serie `daily_revenue` al mismo
`DemandPlanningService`; aquí sólo se adapta el resultado a la forma del tablero.

Si el motor no puede pronosticar (historial insuficiente, sin ventas para el
backtest…) el resultado dice `disponible=False` y el motivo, en vez de inventar
una proyección. Un fallo de la base sí es `AnalyticsQueryError`.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal

from backend.application.forecasting.services.demand_planning_factory import (
    build_demand_planning_service,
)
from backend.domain.analytics.exceptions import AnalyticsQueryError
from backend.domain.forecasting.exceptions import ForecastingDomainError
from backend.infrastructure.db.sales_read_source import sales_source

logger = logging.getLogger("spj.bi.forecast")

_CENT = Decimal("0.01")
#: Días reales que el gráfico muestra antes de la proyección (igual que antes).
_REAL_DAYS = 14


class BiForecastQueryService:
    def __init__(self, conn, *, planner=None):
        self._conn = conn
        self._planner = planner
        self._cache: dict = {}

    def _service(self):
        if self._planner is None:
            self._planner = build_demand_planning_service(self._conn)
        return self._planner

    def _forecast(self, branch_id: str, horizon_days: int):
        """(puntos, motivo). Un mismo cálculo por (sucursal, día, horizonte)."""
        key = (branch_id or "", date.today(), int(horizon_days))
        if key not in self._cache:
            try:
                _run, result = self._service().forecast_daily_revenue(
                    branch_id=branch_id or None, horizon_days=int(horizon_days),
                    as_of=date.today())
                self._cache[key] = (result.points, "")
            except ForecastingDomainError as exc:
                # Sin historial suficiente, sin ventas para el backtest, etc.: no
                # hay pronóstico, y el tablero lo dice. No es un fallo de consulta.
                self._cache[key] = ((), str(exc))
            except Exception as exc:  # noqa: BLE001 - se informa como error de consulta
                logger.warning("forecast_daily_revenue: %s", exc)
                raise AnalyticsQueryError(f"Pronóstico de ingreso fallido: {exc}") from exc
        return self._cache[key]

    def next_week_prediction(self, f, window_days: int = 30) -> dict:
        """Ingreso proyectado de los próximos 7 días (suma de los puntos del modelo).

        `window_days` ya no se usa: la ventana de entrenamiento es la del modelo
        activo (`ForecastModelDefinition.training_window_days`). Se conserva el
        parámetro por compatibilidad de firma.

        Ingreso en `Decimal` a centavos, igual que el motor: un `float` aquí
        perdería precisión de dinero (`test_no_monetary_float.py`).
        """
        points, motivo = self._forecast(f.branch_id, 7)
        if not points:
            return {"value": Decimal("0.00"), "avg_dia": Decimal("0.00"), "muestras": 0,
                    "disponible": False, "motivo": motivo}
        total = sum((p.point_forecast for p in points), Decimal("0")).quantize(_CENT)
        avg = (total / len(points)).quantize(_CENT)
        return {"value": total, "avg_dia": avg, "muestras": len(points),
                "disponible": True, "motivo": ""}

    def _daily_sales(self, branch_id: str, days: int) -> list[float]:
        """Ingreso real de los últimos `days` días (sólo para pintar el gráfico)."""
        sql = (f"SELECT DATE(fecha) d, COALESCE(SUM(total),0) t FROM {sales_source(self._conn)} "
               "WHERE estado='completada' AND DATE(fecha) >= DATE('now', ?) ")
        params: list = [f"-{int(days)} days"]
        if branch_id:
            sql += "AND sucursal_id = ? "
            params.append(str(branch_id))
        sql += "GROUP BY d ORDER BY d"
        try:
            return [float(r[1] or 0) for r in self._conn.execute(sql, params).fetchall()]
        except Exception as e:
            logger.warning("_daily_sales: %s", e)
            raise AnalyticsQueryError(f"Consulta de pronóstico fallida: {e}") from e

    def forecast_series(self, f, dias: int = 7) -> dict:
        """Serie real (últimos 14 días) vs pronóstico del modelo, para graficar."""
        vals = self._daily_sales(f.branch_id, days=_REAL_DAYS)
        hoy = date.today()
        n = len(vals)
        real_labels = [(hoy - timedelta(days=(n - 1 - i))).strftime("%d/%m") for i in range(n)]
        points, _motivo = self._forecast(f.branch_id, dias)
        fc_labels = [p.timestamp.strftime("%d/%m") for p in points]
        return {
            "labels": real_labels + fc_labels,
            "real": vals + [None] * len(points),
            "pronostico": [None] * n + [float(p.point_forecast.quantize(_CENT))
                                        for p in points],
        }
