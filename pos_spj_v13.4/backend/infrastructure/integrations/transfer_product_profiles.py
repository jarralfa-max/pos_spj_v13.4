"""Perfil de producto para Transferencias, leído del maestro de Productos
(SDLC-TRF-001). Implementa los cuatro puertos de
``backend/application/transfers/integrations/product_profiles.py``:

- peso variable: ``products.catch_weight_enabled`` o ``product_catch_weight_config.enabled``;
- lote: ``products.lot_controlled``; caducidad: ``products.expiration_controlled``;
- calidad: ``products.quality_controlled`` o ``product_quality_profiles.inspection_required``;
- temperatura: ``product_quality_profiles.temperature_required`` con límites de
  transporte de ``product_logistics_profiles`` (sin límites, el perfil se rechaza:
  no se inventan temperaturas).

Una base sin alguna de esas tablas responde «no exige» para ese aspecto.
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

from backend.shared.ids import derived_uuidv7

from backend.application.transfers.integrations.product_profiles import (
    CanonicalProductTransferProfileQueryService,
    ProductQualityTransferRules,
)


class _Sqlite:
    def __init__(self, connection) -> None:
        self._conn = connection

    def _one(self, sql: str, params: tuple):
        try:
            return self._conn.execute(sql, params).fetchone()
        except sqlite3.OperationalError:
            return None

    def _flag(self, sql: str, params: tuple) -> bool:
        row = self._one(sql, params)
        return bool(row and row[0])


class SqliteProductTransferRules(_Sqlite):
    def is_unit_supported(self, *, product_id: str, unit_id: str) -> bool:
        return True

    def is_catch_weight(self, product_id: str) -> bool:
        return (self._flag("SELECT catch_weight_enabled FROM products WHERE id=?", (product_id,))
                or self._flag("SELECT enabled FROM product_catch_weight_config"
                              " WHERE product_id=?", (product_id,)))

    def requires_expiration_tracking(self, product_id: str) -> bool:
        return self._flag("SELECT expiration_controlled FROM products WHERE id=?", (product_id,))

    def get_transfer_rules(self, product_id: str) -> ProductQualityTransferRules:
        quality = self._one("SELECT inspection_required, temperature_required"
                            " FROM product_quality_profiles WHERE product_id=?", (product_id,))
        limits = self._one("SELECT transport_temp_min, transport_temp_max"
                           " FROM product_logistics_profiles WHERE product_id=?", (product_id,))
        return ProductQualityTransferRules(
            lot_required=self._flag("SELECT lot_controlled FROM products WHERE id=?",
                                    (product_id,)),
            quality_required=(self._flag("SELECT quality_controlled FROM products WHERE id=?",
                                         (product_id,)) or bool(quality and quality[0])),
            temperature_required=bool(quality and quality[1]),
            minimum_temperature=_dec(limits[0]) if limits else None,
            maximum_temperature=_dec(limits[1]) if limits else None,
            temperature_warning_margin=None)


def _dec(value) -> Decimal | None:
    return None if value in (None, "") else Decimal(str(value))


def build_transfer_product_profiles(connection) -> CanonicalProductTransferProfileQueryService:
    rules = SqliteProductTransferRules(connection)
    return CanonicalProductTransferProfileQueryService(rules, rules, rules, rules)


class InventoryHoldQualityGateway:
    """Retención de calidad de una recepción de transferencia (SDLC-TRF-001).

    La mercancía que el perfil o la cadena de frío retienen entra al bucket
    ``PENDING_INSPECTION``/``QUARANTINED`` (``TransferReceiptAdapter``), que no
    está disponible para venta; se libera o bloquea con la inspección de
    recepción de Inventario (``InspectReceiptUseCase``). Aquí sólo se deja el
    rastro de auditoría, en la misma transacción que la recepción.
    """

    def __init__(self, connection) -> None:
        self._conn = connection

    def request_inspection(self, *, transfer_id: str, shipment_id: str, receipt_id: str,
                           transfer_line_id: str, product_id: str, lot_id: str | None,
                           reason: str | None, operation_id: str) -> None:
        from backend.infrastructure.db.repositories.inventory.unit_of_work import (
            InventoryUnitOfWork,
        )
        with InventoryUnitOfWork(self._conn, owns_transaction=False) as uow:
            uow.audit.record(entity_type="TRANSFER_RECEIPT", entity_id=receipt_id,
                             action="HELD_FOR_INSPECTION", user_id=None,
                             operation_id=derived_uuidv7(operation_id, str(transfer_line_id)),
                             reason=reason or "Perfil del producto", product_id=product_id,
                             lot_id=lot_id)
