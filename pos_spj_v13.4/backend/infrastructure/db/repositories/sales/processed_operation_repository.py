"""Operaciones de Ventas ya aplicadas (SDLC-ARQ-IDEM-002, migración 400).

Mismo patrón que `CashIdempotencyRepository` (`cash_processed_operations`): el
caso de uso registra su `operation_id` en la MISMA transacción que su efecto;
si la transacción se deshace, el registro también. Repetir la operación con
esa clave devuelve el resultado guardado en vez de aplicarla otra vez.
"""

from __future__ import annotations

import json
from typing import Any

from backend.infrastructure.db.repositories.sales.base import SalesRepositoryBase, now_iso
from backend.shared.ids import new_uuid


class SalesProcessedOperationRepository(SalesRepositoryBase):
    def get(self, operation_id: str) -> dict | None:
        row = self._query_one(
            "SELECT operation_id, operation_type, sale_id, request_json, result_json,"
            " processed_at FROM sales_processed_operations WHERE operation_id=?",
            (operation_id,))
        if row is None:
            return None
        return {**row, "request": json.loads(row["request_json"]),
                "result": json.loads(row["result_json"])}

    def add(self, *, operation_id: str, operation_type: str, sale_id: str,
            request: dict[str, Any], result: dict[str, Any]) -> None:
        self._execute(
            "INSERT INTO sales_processed_operations (id, operation_id, operation_type, sale_id,"
            " request_json, result_json, processed_at) VALUES (?,?,?,?,?,?,?)",
            (new_uuid(), operation_id, operation_type, sale_id,
             json.dumps(request, sort_keys=True, default=str),
             json.dumps(result, sort_keys=True, default=str), now_iso()))
