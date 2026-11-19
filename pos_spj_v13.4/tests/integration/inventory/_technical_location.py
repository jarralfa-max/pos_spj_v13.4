"""Ubicación técnica AVAILABLE para almacenes de prueba (SDLC-INV-003).

Desde el resolvedor único de ubicación, un movimiento sin ubicación explícita
cae en la ubicación técnica AVAILABLE del almacén (o en la que ya guarda la
existencia); un almacén sin ella falla con un error claro en vez de inventar
una ubicación con el id de la sucursal o del almacén. Las bases mínimas de
prueba que usan almacenes de fantasía («w1», «b1») la siembran con esto.
"""
from __future__ import annotations

from backend.application.inventory.use_cases.ensure_technical_locations import technical_code
from backend.domain.inventory.enums import TechnicalLocationType
from backend.shared.ids import new_uuid


def seed_available_location(conn, warehouse_id: str) -> str:
    location_id = new_uuid()
    conn.execute(
        "INSERT INTO storage_locations (id, warehouse_id, code, name, location_type, status)"
        " VALUES (?,?,?,?,?, 'ACTIVE')",
        (location_id, warehouse_id, technical_code(TechnicalLocationType.AVAILABLE),
         "Disponible", TechnicalLocationType.AVAILABLE.value))
    conn.commit()
    return location_id
