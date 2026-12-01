"""SQLite implementation of TimeSeriesReaderPort for `daily_sales_by_product`
(BI-8).

Lee las mismas vistas unificadas que `BiSalesQueryService`
(`v_ventas_unificada`/`v_detalles_venta_unificada`, migraciones 256/257) y no
las tablas legacy, que dejaban la demanda del POS fuera del forecast. Sin
esquema nuevo ni tabla de snapshots. Any
calendar day in the requested range with no matching sales row comes back as
an explicit imputed-zero `TimeSeriesObservation` (§18) — the reader never
silently drops a gap day, and never claims a gap was genuine zero demand
without saying so via `imputation_reason`.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from backend.domain.forecasting.value_objects.time_series import TimeSeriesObservation
from backend.infrastructure.db.sales_read_source import sale_lines_source, sales_source

SERIES_KEY = "daily_sales_by_product"
REVENUE_SERIES_KEY = "daily_revenue"


def _fill_gaps(by_date: dict, date_from: date, date_to: date) -> tuple[TimeSeriesObservation, ...]:
    observations: list[TimeSeriesObservation] = []
    current = date_from
    while current <= date_to:
        key = current.isoformat()
        if key in by_date:
            observations.append(TimeSeriesObservation(timestamp=current, value=by_date[key]))
        else:
            observations.append(TimeSeriesObservation(
                timestamp=current, value=Decimal("0"), is_imputed=True,
                imputation_reason="no_sales_recorded"))
        current += timedelta(days=1)
    return tuple(observations)


class SqliteDailyProductSalesReader:
    def __init__(self, conn) -> None:
        self._conn = conn

    def read_observations(
        self,
        series_key: str,
        dimension_filter: dict[str, str],
        date_from: date,
        date_to: date,
    ) -> tuple[TimeSeriesObservation, ...]:
        if series_key != SERIES_KEY:
            raise ValueError(
                f"{type(self).__name__} only serves {SERIES_KEY!r}, got {series_key!r}"
            )
        product_id = dimension_filter.get("product")
        if not product_id:
            raise ValueError("dimension_filter['product'] is required for daily_sales_by_product")
        branch_id = dimension_filter.get("branch")

        clauses = ["v.estado = 'completada'", "DATE(v.fecha) BETWEEN ? AND ?", "dv.producto_id = ?"]
        params: list = [date_from.isoformat(), date_to.isoformat(), product_id]
        if branch_id:
            clauses.append("v.sucursal_id = ?")
            params.append(branch_id)
        where = " AND ".join(clauses)

        rows = self._conn.execute(
            "SELECT DATE(v.fecha) AS d, SUM(dv.cantidad) AS qty "
            f"FROM {sale_lines_source(self._conn)} dv"
            f" JOIN {sales_source(self._conn)} v ON v.id = dv.venta_id "
            f"WHERE {where} GROUP BY d",
            params,
        ).fetchall()
        by_date = {r[0]: Decimal(str(r[1] or 0)) for r in rows}

        observations: list[TimeSeriesObservation] = []
        current = date_from
        while current <= date_to:
            key = current.isoformat()
            if key in by_date:
                observations.append(TimeSeriesObservation(timestamp=current, value=by_date[key]))
            else:
                observations.append(TimeSeriesObservation(
                    timestamp=current, value=Decimal("0"), is_imputed=True,
                    imputation_reason="no_sales_recorded",
                ))
            current += timedelta(days=1)
        return tuple(observations)


class SqliteDailyRevenueReader:
    """`daily_revenue` (SDLC-BI-003): total vendido por día, en `Decimal`."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def read_observations(self, series_key: str, dimension_filter: dict[str, str],
                          date_from: date, date_to: date) -> tuple[TimeSeriesObservation, ...]:
        if series_key != REVENUE_SERIES_KEY:
            raise ValueError(
                f"{type(self).__name__} only serves {REVENUE_SERIES_KEY!r}, got {series_key!r}")
        clauses = ["v.estado = 'completada'", "DATE(v.fecha) BETWEEN ? AND ?"]
        params: list = [date_from.isoformat(), date_to.isoformat()]
        branch_id = dimension_filter.get("branch")
        if branch_id:
            clauses.append("v.sucursal_id = ?")
            params.append(branch_id)
        rows = self._conn.execute(
            "SELECT DATE(v.fecha) AS d, SUM(v.total) AS t "
            f"FROM {sales_source(self._conn)} v WHERE {' AND '.join(clauses)} GROUP BY d",
            params).fetchall()
        return _fill_gaps({r[0]: Decimal(str(r[1] or 0)) for r in rows}, date_from, date_to)


class SqliteForecastingSeriesReader:
    """Un lector por serie del catálogo, detrás de un solo `TimeSeriesReaderPort`."""

    def __init__(self, conn) -> None:
        self._readers = {SERIES_KEY: SqliteDailyProductSalesReader(conn),
                         REVENUE_SERIES_KEY: SqliteDailyRevenueReader(conn)}

    def read_observations(self, series_key: str, dimension_filter: dict[str, str],
                          date_from: date, date_to: date) -> tuple[TimeSeriesObservation, ...]:
        reader = self._readers.get(series_key)
        if reader is None:
            raise ValueError(f"Serie sin lector: {series_key!r}")
        return reader.read_observations(series_key, dimension_filter, date_from, date_to)
