"""Planeación de Compras: la pantalla PyQt no ejecuta SQL (usa QueryService)."""
from __future__ import annotations

# La pantalla legacy `modulos/planeacion_compras.py` ya no existe; la ausencia de
# SQL en la UI la vigila `tests/architecture/test_no_forecast_sql_in_pyqt.py`
# (SDLC-CORE-011).


def test_planning_read_service_provides_required_reads():
    from backend.application.queries.purchase_planning_query_service import (
        PurchasePlanningReadService,
    )

    for method in ("list_forecastable_products", "last_purchase_cost",
                   "sales_history", "current_stock"):
        assert callable(getattr(PurchasePlanningReadService, method))
