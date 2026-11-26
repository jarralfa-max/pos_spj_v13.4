"""Cobertura de tablas críticas de una base abierta (SDLC-CORE-008).

Antes vivía sólo en `scripts/verify_tables.py` y `backend/bootstrap` la importaba
desde `scripts` (namespace raíz prohibido por §15). Ahora el arranque la pide
aquí con la conexión que ya tiene abierta, y el script de diagnóstico reutiliza
esta misma función.
"""
from __future__ import annotations

# PROD-22: el maestro de productos es `products` (la tabla legacy `productos`
# se retira con la migración 325) y la existencia vive en `inventory_balances`.
TABLAS_CRITICAS = [
    "products", "clientes", "ventas", "detalle_ventas",
    "sucursales", "usuarios", "empleados", "proveedores",
    "categorias", "inventario",
]

_EQUIVALENCIAS = {
    "inventario": {"inventario", "inventory_balances"},
    "detalle_ventas": {"detalle_ventas", "venta_items", "sale_items"},
}


def critical_table_coverage(conn) -> dict:
    """cobertura_pct, faltantes, total_criticas y existentes de la base `conn`."""
    existentes = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    faltantes = [tabla for tabla in TABLAS_CRITICAS
                 if not (existentes & _EQUIVALENCIAS.get(tabla, {tabla}))]
    total = len(TABLAS_CRITICAS)
    presentes = total - len(faltantes)
    return {
        "cobertura_pct": round(presentes / total * 100, 1) if total else 100.0,
        "faltantes": faltantes,
        "total_criticas": total,
        "existentes": sorted(existentes),
    }
