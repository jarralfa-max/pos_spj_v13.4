"""Transformación directa — qué se puede despiezar y qué se espera
(auditoría de Producción cárnica 32cfbf, 2026-10-16).

Origen: los LOTES ya recibidos y disponibles en el almacén de producción de la
sucursal, de productos con perfil de rendimiento activo. Nunca se vuelve a
registrar la compra ni se transforma mercancía pendiente de Calidad: esos lotes
se muestran, pero con el motivo por el que no se pueden usar.

Lo esperado sale de la MISMA foto que congela «Preparar»
(`ProductsRecipeSnapshotAdapter` + la estrategia de ejecución): el perfil de
rendimiento manda, así que kg esperados = entrada × % / 100 y el % mostrado es
ese mismo. No hay un segundo cálculo que pueda contradecir a la orden.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal

from backend.domain.meat_processing.enums import ProcessType

logger = logging.getLogger("spj.meat_processing.direct_transformation_query")

_KG = Decimal("0.001")
_ZERO = Decimal("0")
#: Unidades de peso → factor a kg (SDLC-PROC-002: conversión explícita).
_TO_KG = {"KG": Decimal("1"), "G": Decimal("0.001"), "TON": Decimal("1000")}
_HUNDRED = Decimal("100")
_NON_STOCK = ("WASTE", "LOSS")
_QUALITY_LABELS = {
    "RELEASED": "Liberado", "PENDING_INSPECTION": "Pendiente de inspección en Calidad",
    "QUARANTINED": "En cuarentena", "BLOCKED": "Bloqueado", "REJECTED": "Rechazado",
}
OUTPUT_TYPE_LABELS = {
    "MAIN_PRODUCT": "Principal", "CO_PRODUCT": "Coproducto", "BY_PRODUCT": "Subproducto",
    "WASTE": "Merma", "LOSS": "Pérdida", "SEMI_FINISHED": "Semiterminado",
    "REWORKABLE": "Reprocesable",
}


class DirectTransformationQueryError(RuntimeError):
    """La consulta de lotes falló: no es lo mismo que «no hay lotes»."""


@dataclass(frozen=True)
class DirectTransformationLot:
    lot_id: str
    product_id: str
    product_name: str
    warehouse_id: str
    warehouse_name: str
    available_kg: Decimal
    receipt_folio: str
    supplier_name: str
    received_at: str
    expiration_date: str
    quality_label: str
    #: Motivo por el que NO se puede transformar (vacío = se puede).
    blocked_reason: str = ""
    #: SDLC-PROC-002: piezas disponibles (productos con unidad base de conteo)
    #: y unidad base del producto. ``available_kg`` es siempre peso neto.
    available_pieces: Decimal = Decimal("0")
    base_unit_code: str = ""

    @property
    def eligible(self) -> bool:
        return not self.blocked_reason


@dataclass(frozen=True)
class DirectTransformationPreviewRow:
    product_id: str
    product_name: str
    output_type: str
    type_label: str
    expected_pct: Decimal
    expected_kg: Decimal
    goes_to_stock: bool


@dataclass(frozen=True)
class DirectTransformationPreview:
    problem: str | None
    rows: tuple[DirectTransformationPreviewRow, ...] = ()
    total_pct: Decimal = Decimal("0")
    #: Lo que el perfil no asigna a ninguna salida (100 % − suma): se clasifica
    #: como diferencia técnica, nunca se inventaría como producto.
    unassigned_kg: Decimal = Decimal("0")
    tolerance_pct: Decimal | None = None
    effective_version: str = ""
    names: dict = field(default_factory=dict)


def _dec(valor) -> Decimal:
    return Decimal(str(valor)) if valor not in (None, "") else _ZERO


class DirectTransformationQueryService:
    def __init__(self, connection) -> None:
        self._conn = connection

    # ── origen ──────────────────────────────────────────────────────────────
    def production_warehouses(self, branch_id: str) -> list[str]:
        from backend.application.logistics.warehouse_directory import (
            WarehouseDirectoryQueryService,
        )
        return WarehouseDirectoryQueryService(self._conn).warehouses_for_purpose(
            branch_id, "PRODUCTION")

    def products_with_active_yield(self) -> set[str]:
        try:
            filas = self._conn.execute(
                "SELECT DISTINCT yp.input_product_id FROM yield_profiles yp"
                " JOIN yield_profile_versions v ON v.yield_profile_id = yp.id"
                " WHERE COALESCE(yp.active, 1) = 1 AND v.status = 'ACTIVE'").fetchall()
        except sqlite3.OperationalError:
            return set()
        return {str(r[0]) for r in filas}

    def unavailable_reason(self, branch_id: str) -> str | None:
        """Por qué no hay nada que transformar, o None."""
        if not branch_id:
            return "La sesión no tiene sucursal activa."
        if not self.production_warehouses(branch_id):
            return ("La sucursal no tiene un almacén habilitado para producción. Márcalo en "
                    "Inventario → Almacenes (casilla «Producción»).")
        if not self.products_with_active_yield():
            return ("Ningún producto tiene un perfil de rendimiento ACTIVO. Créalo y actívalo "
                    "en Productos → Rendimientos.")
        try:
            lotes = self.lots(branch_id)
        except DirectTransformationQueryError as exc:
            return f"No se pudo consultar los lotes disponibles: {exc}"
        if not lotes:
            return ("No hay existencia con lote de los productos con perfil de rendimiento en "
                    "el almacén de producción.")
        return None

    def lots(self, branch_id: str) -> list[DirectTransformationLot]:
        """Lotes disponibles en los almacenes de producción.

        SDLC-PROC-002: los saldos son texto decimal y se suman con ``Decimal``
        (antes ``CAST AS REAL``). La unidad base del producto (perfil del
        producto: ``products.base_unit_id`` → ``units_of_measure``) decide qué es
        el peso neto: en unidades de peso, la cantidad convertida a kg; en
        piezas, el peso observado del saldo. Sin peso neto el lote se muestra
        bloqueado pidiendo pesaje. Un fallo de consulta lanza
        ``DirectTransformationQueryError``.
        """
        almacenes = self.production_warehouses(branch_id)
        productos = self.products_with_active_yield()
        if not almacenes or not productos:
            return []
        marcas_a = ",".join("?" for _ in almacenes)
        marcas_p = ",".join("?" for _ in productos)
        try:
            filas = self._conn.execute(
                "SELECT b.lot_id, b.product_id, p.name, b.warehouse_id, w.name,"
                " b.quantity, b.reserved_quantity, b.weight, b.reserved_weight,"
                " l.quality_status, l.expiration_date, l.created_at, l.origin_document_id,"
                " COALESCE(u.code, u2.code, ''), COALESCE(u.dimension, u2.dimension, '')"
                " FROM inventory_balances b"
                " JOIN inventory_lots l ON l.id = b.lot_id"
                " JOIN products p ON p.id = b.product_id"
                " LEFT JOIN warehouses w ON w.id = b.warehouse_id"
                " LEFT JOIN units_of_measure u ON u.id = p.base_unit_id"
                " LEFT JOIN units_of_measure u2"
                " ON UPPER(u2.code) = UPPER(TRIM(p.base_unit_id))"
                f" WHERE b.branch_id = ? AND b.warehouse_id IN ({marcas_a})"
                f" AND b.product_id IN ({marcas_p}) AND b.inventory_status = 'AVAILABLE'"
                " AND COALESCE(b.lot_id, '') <> ''"
                " ORDER BY l.created_at, b.lot_id", (branch_id, *almacenes, *productos)).fetchall()
        except sqlite3.OperationalError as exc:
            logger.exception("lotes para transformación directa no disponibles")
            raise DirectTransformationQueryError(str(exc)) from exc
        grupos: dict[tuple, dict] = {}
        for (lot_id, pid, nombre, almacen, almacen_nombre, cantidad, reservada, peso,
             peso_reservado, calidad, caducidad, creado, documento, unidad,
             dimension) in filas:
            g = grupos.setdefault((str(lot_id), str(pid), str(almacen)), {
                "nombre": nombre, "almacen_nombre": almacen_nombre, "calidad": calidad,
                "caducidad": caducidad, "creado": creado, "documento": documento,
                "unidad": str(unidad or "").upper(), "dimension": str(dimension or "").upper(),
                "cantidad": _ZERO, "peso": _ZERO})
            g["cantidad"] += _dec(cantidad) - _dec(reservada)
            g["peso"] += _dec(peso) - _dec(peso_reservado)
        resultado = []
        for (lot_id, pid, almacen), g in grupos.items():
            kg, piezas, motivo = self._net_weight(g)
            if kg <= 0 and piezas <= 0:
                continue
            folio, proveedor = self._receipt(g["documento"])
            if not motivo and g["calidad"] != "RELEASED":
                motivo = (f"Lote {_QUALITY_LABELS.get(g['calidad'], g['calidad']).lower()}: "
                          "Calidad debe liberarlo antes de transformarlo.")
            resultado.append(DirectTransformationLot(
                lot_id=lot_id, product_id=pid, product_name=str(g["nombre"] or ""),
                warehouse_id=almacen, warehouse_name=str(g["almacen_nombre"] or ""),
                available_kg=kg, receipt_folio=folio, supplier_name=proveedor,
                received_at=str(g["creado"] or "")[:10],
                expiration_date=str(g["caducidad"] or ""),
                quality_label=_QUALITY_LABELS.get(g["calidad"], str(g["calidad"] or "")),
                blocked_reason=motivo, available_pieces=piezas, base_unit_code=g["unidad"]))
        return resultado

    @staticmethod
    def _net_weight(g: dict) -> tuple[Decimal, Decimal, str]:
        """(kg netos, piezas, motivo de bloqueo) según la unidad base."""
        if g["dimension"] == "WEIGHT":
            factor = _TO_KG.get(g["unidad"])
            if factor is None:
                return _ZERO, _ZERO, (f"La unidad base {g['unidad']} no tiene conversión a kg "
                                      "para el despiece.")
            return (g["cantidad"] * factor).quantize(_KG), _ZERO, ""
        if g["dimension"] == "COUNT":
            kg = g["peso"].quantize(_KG)
            if kg <= 0:
                return _ZERO, g["cantidad"], ("Sin peso neto registrado: pesa el lote antes "
                                              "del despiece.")
            return kg, g["cantidad"], ""
        return _ZERO, g["cantidad"], ("El producto no tiene unidad base definida en su perfil; "
                                      "defínela en Productos antes del despiece.")

    def lot(self, branch_id: str, lot_id: str) -> DirectTransformationLot | None:
        return next((x for x in self.lots(branch_id) if x.lot_id == lot_id), None)

    def _receipt(self, document_id) -> tuple[str, str]:
        """(folio de la recepción, proveedor) del documento que creó el lote."""
        if not document_id:
            return "", ""
        try:
            fila = self._conn.execute(
                "SELECT document_number, supplier_id FROM goods_receipts WHERE id=?",
                (document_id,)).fetchone()
        except sqlite3.OperationalError:
            return "", ""
        if fila is None:
            return "", ""
        return str(fila[0] or ""), self._supplier_name(fila[1])

    def _supplier_name(self, supplier_id) -> str:
        if not supplier_id:
            return ""
        for consulta in ("SELECT COALESCE(NULLIF(trade_name, ''), legal_name)"
                         " FROM supplier_master WHERE id=?",
                         "SELECT nombre FROM proveedores WHERE id=?"):
            try:
                fila = self._conn.execute(consulta, (supplier_id,)).fetchone()
            except sqlite3.OperationalError:
                continue
            if fila and fila[0]:
                return str(fila[0])
        return ""

    # ── lo esperado ─────────────────────────────────────────────────────────
    def preview(self, product_id: str, input_kg) -> DirectTransformationPreview:
        from backend.application.meat_processing.integrations.products_recipe_snapshot_adapter import (
            ProductsRecipeSnapshotAdapter,
        )
        from backend.domain.meat_processing.policies.master_data_requirement_policy import (
            ProcessingMasterDataRequirementPolicy,
        )
        from backend.domain.meat_processing.services.processing_execution_strategy import (
            strategy_for,
        )

        entrada = Decimal(str(input_kg or 0))
        snapshot = ProductsRecipeSnapshotAdapter(self._conn).resolve(
            target_product_id=product_id, process_type=ProcessType.DISASSEMBLY)
        chequeo = ProcessingMasterDataRequirementPolicy().check(
            ProcessType.DISASSEMBLY, snapshot)
        if not chequeo.ok:
            return DirectTransformationPreview(problem=chequeo.message())
        nombres = self._names([o.product_id for o in snapshot.outputs])
        filas = []
        total_pct = Decimal("0")
        for e in strategy_for(snapshot).expected_outputs(snapshot, entrada):
            total_pct += e.expected_yield_pct
            filas.append(DirectTransformationPreviewRow(
                product_id=e.product_id, product_name=nombres.get(e.product_id, ""),
                output_type=e.output_type,
                type_label=OUTPUT_TYPE_LABELS.get(e.output_type, e.output_type),
                expected_pct=e.expected_yield_pct, expected_kg=e.expected_weight,
                goes_to_stock=e.goes_to_stock))
        sin_asignar = ((_HUNDRED - total_pct) * entrada / _HUNDRED).quantize(_KG)
        return DirectTransformationPreview(
            problem=None, rows=tuple(filas), total_pct=total_pct, unassigned_kg=sin_asignar,
            tolerance_pct=snapshot.tolerance_pct, effective_version=snapshot.effective_version,
            names=nombres)

    def _names(self, product_ids) -> dict[str, str]:
        ids = sorted(set(product_ids))
        if not ids:
            return {}
        try:
            filas = self._conn.execute(
                f"SELECT id, name FROM products WHERE id IN ({','.join('?' for _ in ids)})",
                tuple(ids)).fetchall()
        except sqlite3.OperationalError:
            return {}
        return {str(r[0]): str(r[1] or "") for r in filas}
