"""Proyecciones centrales de Ventas e Inventario (arquitectura híbrida, Slice 5).

El servidor central NO recalcula reglas de negocio: proyecta lo que la estación
ya decidió y dejó en el libro de hechos.

* `SALE_COMPLETED` → venta con totales, renglones y pagos tal como la cerró la caja.
* `SALE_CANCELLED` / `SALE_REVERSED` → cambia el estado de la venta (si existe).
* `SALE_RETURNED` → una devolución con su importe.
* `INVENTORY_MOVEMENT_POSTED` / `INVENTORY_MOVEMENT_REVERSED` → el movimiento con
  los efectos EXACTOS que aplicó a los saldos de la estación (Slice 5 los agregó
  al evento). La existencia central es la suma de esos efectos.

Cada hecho se proyecta UNA vez (registro por hecho y proyector); un hecho que
falla queda en ERROR con su motivo y no traba a los siguientes. Los traductores
de abajo son funciones puras (hecho → renglones): se prueban sin base.

Hechos fuera de orden (SDLC-SYNC-003):

* el que necesita otro que aún no llega (una reversa antes que su movimiento, una
  cancelación antes que su venta, un cierre antes que su apertura) queda en ERROR
  `DEPENDENCY_MISSING` y se reintenta solo en cada corrida, al final del lote,
  hasta que llega su dependencia. Un UPDATE que no tocó ninguna fila ya no se
  registra como OK;
* cualquier otro ERROR se reintenta a pedido (`run_once(retry_errors=True)`,
  `scripts/central_stations.py project --retry-errors`);
* crédito, puntos y unidades organizacionales no aceptan un hecho más viejo que
  el último proyectado del mismo agregado y la misma estación: queda SKIPPED
  `SUPERSEDED`. Las versiones de dos estaciones distintas no se comparan entre sí;
  detectar esa concurrencia es SDLC-ARQ-SYNC-001.

Conflictos entre estaciones (SDLC-ARQ-SYNC-001), que quedan OPEN en
`sync_conflicts`. Detectar no decide quién gana: el hecho se proyecta igual.

* `DOUBLE_OPEN_SHIFT`: un turno se abre en una caja que ya tiene otro sin cerrar
  (§8 de los requisitos: sin turnos duplicados).
* `CROSS_STATION_OVERSELL`: una salida deja negativa la existencia de un producto
  en un almacén que movieron dos o más estaciones. La autoridad del inventario es
  la estación (decisión 2026-11-02), así que se detecta, no se previene. Que una
  sola estación quede en negativo es su propia política, no un conflicto.

Seguridad (SDLC-SYNC-006, Slice 7): usuarios, roles y asignaciones de rol se
guardan como VERSIONES con vigencia (`central_security_versions`), nunca se
sobrescriben. Ver `_security`: SUPERSEDED, DEPENDENCY_MISSING,
`SECURITY_CONCURRENT_CHANGE` (rige lo más restrictivo, D1) y
`SECURITY_IDENTITY_COLLISION` (sin fusión, D3).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Protocol

from backend.domain.security.events import SecurityEvents
from backend.domain.security.replication_snapshot import (
    ROLE,
    ROLE_ASSIGNMENT,
    USER,
    SnapshotError,
    merge_restrictive,
    snapshot_from_dict,
)
from backend.shared.ids import SYSTEM_ROLE_UUIDS

logger = logging.getLogger("spj.sync.projection")

PROJECTOR = "central_v1"


class ProjectionError(ValueError):
    """El hecho no trae lo que la proyección necesita."""


DEPENDENCY_MISSING = "DEPENDENCY_MISSING"
SUPERSEDED = "SUPERSEDED"


class ProjectionDependencyMissing(ProjectionError):
    """Falta el hecho del que éste depende; se reintenta cuando llegue."""

    def __init__(self, message: str) -> None:
        super().__init__(f"{DEPENDENCY_MISSING}: {message}")


class ProjectionSuperseded(ProjectionError):
    """Ya se proyectó una versión más nueva del mismo agregado."""

    def __init__(self, message: str) -> None:
        super().__init__(f"{SUPERSEDED}: {message}")


def _dec(valor: Any, campo: str) -> Decimal:
    if isinstance(valor, float):
        raise ProjectionError(f"{campo} llegó como float")
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError) as exc:
        raise ProjectionError(f"{campo} no es un número exacto: {valor!r}") from exc
    if not numero.is_finite():
        raise ProjectionError(f"{campo} no es finito")
    return numero


def _opt_dec(valor: Any, campo: str) -> Decimal | None:
    return None if valor in (None, "") else _dec(valor, campo)


# ── traductores puros ────────────────────────────────────────────────────────
def sale_rows(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    try:
        venta = {
            "sale_id": p.get("sale_id") or fact["aggregate_id"],
            "event_id": fact["event_id"], "branch_id": fact["branch_id"],
            "station_id": fact["station_id"], "folio": str(p.get("folio") or ""),
            "customer_id": p.get("customer_id") or None,
            "channel": str(p.get("channel") or "POS"),
            "currency_code": str(p.get("currency_code") or "MXN"),
            "occurred_at": fact["occurred_at"],
            **{campo: _dec(p.get(campo, "0"), campo) for campo in (
                "gross_subtotal", "discount_total", "promotion_total", "coupon_total",
                "loyalty_total", "tax_total", "rounding_adjustment", "total")},
            "change_given": _dec(p.get("change", "0"), "change"),
        }
    except KeyError as exc:
        raise ProjectionError(f"Falta {exc} en SALE_COMPLETED") from exc
    renglones = [{"line_no": i, "product_id": l["product_id"],
                  "quantity": _dec(l["quantity"], "quantity"),
                  "amount": _dec(l["amount"], "amount"),
                  "unit_cost": _opt_dec(l.get("unit_cost"), "unit_cost")}
                 for i, l in enumerate(p.get("lines") or [], start=1)]
    pagos: dict[str, Decimal] = {}
    for pago in p.get("payments") or []:
        pagos[str(pago["method"])] = pagos.get(str(pago["method"]), Decimal("0")) + _dec(
            pago["amount"], "payment.amount")
    return {"sale": venta, "lines": renglones,
            "payments": [{"method": m, "amount": a} for m, a in sorted(pagos.items())]}


def sale_return_row(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    importe = p.get("amount", p.get("refunded_total"))
    if importe in (None, ""):
        raise ProjectionError("SALE_RETURNED sin importe")
    return {"event_id": fact["event_id"], "sale_id": fact["aggregate_id"],
            "branch_id": fact["branch_id"], "amount": _dec(importe, "amount"),
            "occurred_at": fact["occurred_at"]}


def stock_rows(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    if "effects" not in p:
        # Eventos emitidos antes del Slice 5 no traen efectos: no se inventan.
        raise ProjectionError("Movimiento sin efectos (anterior al Slice 5)")
    reversa = fact["event_type"] == "INVENTORY_MOVEMENT_REVERSED"
    movimiento = {
        "movement_id": fact["aggregate_id"], "event_id": fact["event_id"],
        "branch_id": fact["branch_id"],
        "warehouse_id": p.get("warehouse_id"),
        "movement_type": "REVERSAL" if reversa else str(p.get("movement_type") or ""),
        "document_module": p.get("document_module"),
        "document_type": "REVERSAL" if reversa else p.get("source_document_type"),
        "document_id": p.get("reversal_of_id") if reversa else p.get("source_document_id"),
        "reversal_of_id": p.get("reversal_of_id") if reversa else None,
        "occurred_at": p.get("occurred_at") or fact["occurred_at"],
    }
    if not movimiento["warehouse_id"] or not movimiento["movement_type"]:
        raise ProjectionError("Movimiento sin almacén o sin tipo")
    efectos = [{"effect_no": i, "product_id": e["product_id"], "lot_id": e.get("lot_id"),
                "warehouse_id": e.get("warehouse_id") or movimiento["warehouse_id"],
                "location_id": e.get("location_id"),
                "inventory_status": str(e.get("inventory_status") or "AVAILABLE"),
                "quantity_delta": _dec(e.get("quantity_delta", "0"), "quantity_delta"),
                "weight_delta": _dec(e.get("weight_delta", "0"), "weight_delta")}
               for i, e in enumerate(p["effects"], start=1)]
    return {"movement": movimiento, "effects": efectos}


# ── Caja (Slice 6) ───────────────────────────────────────────────────────────
_INFLOW = {"INFLOW", "IN", "ENTRADA"}
_OUTFLOW = {"OUTFLOW", "OUT", "SALIDA"}


def cash_shift_row(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    if "opening_amount" not in p:
        raise ProjectionError("CASH_SHIFT_OPENED sin monto de apertura")
    return {"shift_id": fact["aggregate_id"], "event_id": fact["event_id"],
            "branch_id": fact["branch_id"], "station_id": fact["station_id"],
            "register_id": p.get("register_id"), "cashier_user_id": p.get("cashier_user_id"),
            "opening_amount": _dec(p["opening_amount"], "opening_amount"),
            "opened_at": fact["occurred_at"]}


def cash_movement_row(fact: Mapping[str, Any]) -> dict:
    """Movimiento de caja con importe FIRMADO desde el cajón: entrada +, salida −.
    Un retiro a caja fuerte sale del cajón."""
    p = fact["payload"]
    importe = _dec(p.get("amount"), "amount")
    if fact["event_type"] == "CASH_SAFE_DROP_RECORDED":
        tipo, signo = "SAFE_DROP", Decimal("-1")
    else:
        direccion = str(p.get("direction") or "").upper()
        if direccion in _INFLOW:
            signo = Decimal("1")
        elif direccion in _OUTFLOW:
            signo = Decimal("-1")
        else:
            raise ProjectionError(f"Movimiento de caja sin dirección: {direccion!r}")
        tipo = str(p.get("movement_type") or "MOVEMENT")
    return {"movement_id": fact["aggregate_id"], "event_id": fact["event_id"],
            "branch_id": fact["branch_id"], "shift_id": p.get("shift_id"),
            "movement_kind": tipo, "signed_amount": signo * abs(importe),
            "reversal_of_id": None, "sale_id": p.get("sale_id"),
            "occurred_at": fact["occurred_at"]}


def cash_reversal_row(fact: Mapping[str, Any], original_signed: Decimal | None) -> dict:
    p = fact["payload"]
    if original_signed is None:
        raise ProjectionDependencyMissing("la reversa llegó antes que su movimiento original")
    importe = abs(_dec(p.get("amount"), "amount"))
    signo = Decimal("-1") if original_signed > 0 else Decimal("1")
    return {"movement_id": fact["aggregate_id"], "event_id": fact["event_id"],
            "branch_id": fact["branch_id"], "shift_id": p.get("shift_id"),
            "movement_kind": "REVERSAL", "signed_amount": signo * importe,
            "reversal_of_id": p.get("reversal_of_id"), "sale_id": p.get("sale_id"),
            "occurred_at": fact["occurred_at"]}


def cash_cut_row(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    try:
        return {"cut_id": fact["aggregate_id"], "event_id": fact["event_id"],
                "branch_id": fact["branch_id"], "shift_id": p["shift_id"],
                "document_number": str(p.get("document_number") or ""),
                "expected_cash": _dec(p["expected_cash"], "expected_cash"),
                "counted_cash": _dec(p["counted_cash"], "counted_cash"),
                "difference": _dec(p["difference"], "difference"),
                "business_date": p.get("business_date") or None,
                "occurred_at": fact["occurred_at"]}
    except KeyError as exc:
        raise ProjectionError(f"Corte Z sin {exc}") from exc


# ── Finanzas (Slice 6) ───────────────────────────────────────────────────────
def journal_rows(fact: Mapping[str, Any]) -> dict:
    """Asiento con renglones. Si no cuadra (debe ≠ haber) o no coincide con sus
    totales, NO se proyecta: nunca se corrige un asiento en silencio."""
    p = fact["payload"]
    if not p.get("lines"):
        raise ProjectionError("Asiento sin renglones (anterior al Slice 6)")
    renglones = [{"line_index": int(l.get("line_index", i)),
                  "account_code": str(l.get("account_code") or ""),
                  "account_type": l.get("account_type"),
                  "is_receivable": bool(l.get("is_receivable")),
                  "debit": _dec(l.get("debit", "0"), "debit"),
                  "credit": _dec(l.get("credit", "0"), "credit"),
                  "line_role": l.get("line_role"), "line_branch_id": l.get("branch_id"),
                  "cost_center_id": l.get("cost_center_id"), "customer_id": l.get("customer_id"),
                  "supplier_id": l.get("supplier_id"), "product_id": l.get("product_id")}
                 for i, l in enumerate(p["lines"])]
    if any(not r["account_code"] for r in renglones):
        raise ProjectionError("Renglón sin código de cuenta")
    cargos = sum((r["debit"] for r in renglones), Decimal("0"))
    abonos = sum((r["credit"] for r in renglones), Decimal("0"))
    if cargos != abonos:
        raise ProjectionError(f"ASIENTO_DESCUADRADO: cargos {cargos} ≠ abonos {abonos}")
    total_d = _dec(p.get("total_debits", cargos), "total_debits")
    total_c = _dec(p.get("total_credits", abonos), "total_credits")
    if (total_d, total_c) != (cargos, abonos):
        raise ProjectionError("Los renglones no suman los totales del asiento")
    asiento = {"entry_id": p.get("journal_entry_id") or fact["aggregate_id"],
               "event_id": fact["event_id"], "branch_id": p.get("branch_id") or fact["branch_id"],
               "entry_number": str(p.get("entry_number") or ""),
               "entry_date": p.get("entry_date"), "posting_date": p.get("posting_date"),
               "source_module": p.get("source_module"),
               "source_document_ref": p.get("source_document_id"),
               "posting_purpose": p.get("posting_purpose"),
               "currency_code": str(p.get("currency_code") or "MXN"),
               "base_currency_code": str(p.get("base_currency_code") or "MXN"),
               "total_debits": total_d, "total_credits": total_c,
               "reversal_of_entry_id": p.get("reversal_of_entry_id"),
               "occurred_at": fact["occurred_at"]}
    if not asiento["entry_date"] or not asiento["posting_date"]:
        raise ProjectionError("Asiento sin fechas")
    return {"entry": asiento, "lines": renglones}


# ── Crédito (Slice 6) ────────────────────────────────────────────────────────
_CREDIT_STATUS = {
    "CUSTOMER_CREDIT_APPROVED": "ACTIVE", "CUSTOMER_CREDIT_REOPENED": "ACTIVE",
    "CUSTOMER_CREDIT_SUSPENDED": "SUSPENDED", "CUSTOMER_CREDIT_BLOCKED": "BLOCKED",
    "CUSTOMER_CREDIT_CLOSED": "CLOSED", "CUSTOMER_CREDIT_REJECTED": "REJECTED",
    "CUSTOMER_CREDIT_LIMIT_UPDATED": None, "CUSTOMER_CREDIT_LIMIT_OVERRIDDEN": None,
}


def credit_account_row(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    if not p.get("profile_id") or not p.get("customer_id"):
        raise ProjectionError("Evento de crédito sin cliente o sin perfil")
    limite = p.get("credit_limit", p.get("new_limit"))
    return {"profile_id": p["profile_id"], "customer_id": p["customer_id"],
            "branch_id": fact["branch_id"], "status": _CREDIT_STATUS[fact["event_type"]],
            "credit_limit": _opt_dec(limite, "credit_limit"),
            "event_id": fact["event_id"], "occurred_at": fact["occurred_at"]}


# ── Fidelidad (Slice 6) ──────────────────────────────────────────────────────
def loyalty_transaction_row(fact: Mapping[str, Any]) -> dict:
    libro = fact["payload"].get("ledger")
    if not libro or not libro.get("transaction_id"):
        raise ProjectionError("Evento de puntos sin datos del libro (anterior al Slice 6)")
    return {"transaction_id": libro["transaction_id"], "event_id": fact["event_id"],
            "loyalty_account_id": libro["loyalty_account_id"],
            "customer_id": libro.get("customer_id"), "membership_id": libro.get("membership_id"),
            "branch_id": fact["branch_id"],
            "transaction_type": str(libro.get("transaction_type") or ""),
            "status": str(libro.get("status") or ""),
            "points_amount": _dec(libro.get("points_amount"), "points_amount"),
            "counts_toward_balance": bool(libro.get("counts_toward_balance")),
            "sale_id": libro.get("sale_id"), "occurred_at": fact["occurred_at"]}


_LOYALTY_LEDGER = ("LOYALTY_POINTS_ISSUED", "LOYALTY_POINTS_RESERVED", "LOYALTY_POINTS_REDEEMED",
                   "LOYALTY_POINTS_RELEASED", "LOYALTY_POINTS_EXPIRED", "LOYALTY_POINTS_ADJUSTED",
                   "LOYALTY_TRANSACTION_REVERSED")


# ── Estructura organizacional (auditoría enterprise) ─────────────────────────
#: Cada evento trae la foto COMPLETA de la unidad: el central se queda con la de
#: `updated_at` más reciente (datos maestros, no dinero ni existencias).
ORG_UNIT_EVENTS = ("ORG_UNIT_REGISTERED", "ORG_UNIT_CREATED", "ORG_UNIT_UPDATED",
                   "ORG_UNIT_MOVED", "ORG_UNIT_DEACTIVATED", "ORG_UNIT_REACTIVATED",
                   "ORG_UNIT_CLOSED", "ORG_UNIT_CAPABILITIES_CHANGED")
_ORG_TYPES = {"RETAIL_BRANCH", "PRODUCTION_PLANT", "DISTRIBUTION_CENTER", "WAREHOUSE",
              "CORPORATE_OFFICE", "LOGISTICS_OPERATION", "REGION"}
_ORG_STATUS = {"ACTIVE", "INACTIVE", "CLOSED"}


def org_unit_row(fact: Mapping[str, Any]) -> dict:
    p = fact["payload"]
    faltan = [k for k in ("unit_id", "company_id", "unit_type", "code", "name", "status",
                          "updated_at") if not p.get(k)]
    if faltan:
        raise ProjectionError(f"Evento de unidad organizacional sin {', '.join(faltan)}")
    if p["unit_type"] not in _ORG_TYPES or p["status"] not in _ORG_STATUS:
        raise ProjectionError(f"Tipo o estado de unidad inválido: {p['unit_type']}/{p['status']}")
    return {"unit_id": p["unit_id"], "company_id": p["company_id"],
            "parent_id": p.get("parent_id"), "unit_type": p["unit_type"],
            "code": str(p["code"]), "name": str(p["name"]), "status": p["status"],
            "closed_at": p.get("closed_at"), "capabilities": sorted(p.get("capabilities") or []),
            "source_branch_id": fact["branch_id"], "event_id": fact["event_id"],
            "updated_at": p["updated_at"]}


# ── Seguridad (SDLC-SYNC-006, Slice 7) ───────────────────────────────────────
SECURITY_EVENT_KINDS = {SecurityEvents.USER_SNAPSHOT: USER,
                        SecurityEvents.ROLE_SNAPSHOT: ROLE,
                        SecurityEvents.ROLE_ASSIGNMENT_SNAPSHOT: ROLE_ASSIGNMENT}
SECURITY_CONCURRENT_CHANGE = "SECURITY_CONCURRENT_CHANGE"
SECURITY_IDENTITY_COLLISION = "SECURITY_IDENTITY_COLLISION"
_SYSTEM_ROLE_IDS = frozenset(SYSTEM_ROLE_UUIDS.values())


def _instant(valor: Any) -> datetime:
    if isinstance(valor, datetime):
        instante = valor
    else:
        try:
            instante = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProjectionError(f"Instante inválido: {valor!r}") from exc
    return instante if instante.tzinfo else instante.replace(tzinfo=timezone.utc)


def security_rows(fact: Mapping[str, Any]) -> dict:
    """Hecho de seguridad → versión a proyectar (pura). La foto se valida
    completa y sin campos prohibidos; si no, `ProjectionError`."""
    kind = SECURITY_EVENT_KINDS[fact["event_type"]]
    p = fact["payload"]
    if not isinstance(p, Mapping) or not isinstance(p.get("snapshot"), Mapping):
        raise ProjectionError("Foto de seguridad sin snapshot")
    try:
        foto = snapshot_from_dict(kind, p["snapshot"])
    except SnapshotError as exc:
        raise ProjectionError(f"Foto de seguridad inválida: {exc}") from exc
    if str(foto.aggregate_id) != str(fact["aggregate_id"]):
        raise ProjectionError("La foto no es del agregado del hecho")
    return {"kind": kind, "aggregate_id": str(foto.aggregate_id), "snapshot": foto,
            "base_event_id": p.get("base_event_id") or None,
            "baseline": p.get("baseline") is True,
            "effective_from": _instant(p.get("changed_at") or fact["occurred_at"]),
            "event_id": fact["event_id"], "station_id": str(fact["station_id"])}


def security_user_rows(fact: Mapping[str, Any]) -> dict:
    return security_rows(fact)


def security_role_rows(fact: Mapping[str, Any]) -> dict:
    return security_rows(fact)


def security_assignment_rows(fact: Mapping[str, Any]) -> dict:
    return security_rows(fact)


def _identity_name(foto) -> str | None:
    if foto.kind == USER:
        return foto.username
    if foto.kind == ROLE:
        return foto.name
    return None


# ── ciclo de proyección ──────────────────────────────────────────────────────
class CentralProjectionRepository(Protocol):
    def pending_facts(self, *, projector: str, limit: int,
                      retry_errors: bool = False) -> list[Mapping[str, Any]]: ...
    def last_projected_event(self, kind: str, key: str) -> Mapping[str, Any] | None: ...
    def savepoint(self): ...
    def log(self, *, event_id: str, projector: str, status: str, error: str | None) -> None: ...
    def upsert_sale(self, rows: dict) -> None: ...
    def set_sale_status(self, *, sale_id: str, status: str, event_id: str) -> bool: ...
    def add_sale_return(self, row: dict) -> None: ...
    def add_stock_movement(self, rows: dict) -> None: ...
    def stock_position(self, *, product_id: str,
                       warehouse_id: str) -> tuple[Decimal, list[str]]: ...
    def overlapping_open_shifts(self, *, register_id: str, shift_id: str,
                                opened_at: Any) -> list[Mapping[str, Any]]: ...
    def add_conflict(self, *, event_id: str, kind: str, details: Mapping[str, Any]) -> None: ...
    def open_cash_shift(self, row: dict) -> None: ...
    def close_cash_shift(self, *, shift_id: str, closed_at: Any,
                         z_cut_id: str | None) -> bool: ...
    def add_cash_movement(self, row: dict) -> None: ...
    def cash_movement_signed(self, movement_id: str) -> Decimal | None: ...
    def add_cash_cut(self, row: dict) -> None: ...
    def add_journal_entry(self, rows: dict) -> None: ...
    def upsert_credit_account(self, row: dict) -> None: ...
    def upsert_loyalty_transaction(self, row: dict) -> None: ...
    def upsert_org_unit(self, row: dict) -> None: ...
    # Seguridad (SDLC-SYNC-006): versiones con vigencia, nunca se sobrescriben.
    def security_versions(self, kind: str, aggregate_id: str) -> list[Mapping[str, Any]]: ...
    def current_security_version(self, kind: str,
                                 aggregate_id: str) -> Mapping[str, Any] | None: ...
    def append_security_version(self, row: dict) -> None: ...
    def security_identity_by_name(self, kind: str, name: str) -> list[Mapping[str, Any]]: ...
    def commit(self) -> None: ...


@dataclass(frozen=True)
class ProjectionRun:
    projected: int
    skipped: int
    errors: int


class CentralProjector:
    def __init__(self, repository: CentralProjectionRepository) -> None:
        self._repo = repository
        self._handlers: dict[str, Callable[[Mapping[str, Any]], None]] = {
            "SALE_COMPLETED": lambda f: self._repo.upsert_sale(sale_rows(f)),
            "SALE_CANCELLED": lambda f: self._sale_status(f, "CANCELLED"),
            "SALE_REVERSED": lambda f: self._sale_status(f, "REVERSED"),
            "SALE_RETURNED": lambda f: self._repo.add_sale_return(sale_return_row(f)),
            "INVENTORY_MOVEMENT_POSTED": self._stock,
            "INVENTORY_MOVEMENT_REVERSED": self._stock,
            # Slice 6
            "CASH_SHIFT_OPENED": self._open_shift,
            "CASH_SHIFT_CLOSED": self._close_shift,
            "CASH_SHIFT_FORCE_CLOSED": self._close_shift,
            "CASH_MOVEMENT_RECORDED": lambda f: self._repo.add_cash_movement(cash_movement_row(f)),
            "CASH_SAFE_DROP_RECORDED": lambda f: self._repo.add_cash_movement(cash_movement_row(f)),
            "CASH_MOVEMENT_REVERSED": lambda f: self._repo.add_cash_movement(cash_reversal_row(
                f, self._repo.cash_movement_signed(str(f["payload"].get("reversal_of_id"))))),
            "CASH_Z_CUT_GENERATED": lambda f: self._repo.add_cash_cut(cash_cut_row(f)),
            "JOURNAL_ENTRY_POSTED": lambda f: self._repo.add_journal_entry(journal_rows(f)),
            "JOURNAL_ENTRY_REVERSED": lambda f: self._repo.add_journal_entry(journal_rows(f)),
            **{evento: self._credit for evento in _CREDIT_STATUS},
            **{evento: self._loyalty for evento in _LOYALTY_LEDGER},
            **{evento: self._org_unit for evento in ORG_UNIT_EVENTS},
            **{evento: self._security for evento in SECURITY_EVENT_KINDS},
        }

    def _stock(self, fact) -> None:
        filas = stock_rows(fact)
        self._repo.add_stock_movement(filas)
        salidas = sorted({(e["product_id"], e["warehouse_id"]) for e in filas["effects"]
                          if e["quantity_delta"] < 0})
        for producto, almacen in salidas:
            saldo, estaciones = self._repo.stock_position(product_id=producto,
                                                          warehouse_id=almacen)
            if saldo < 0 and len(set(estaciones)) > 1:
                self._repo.add_conflict(
                    event_id=fact["event_id"], kind="CROSS_STATION_OVERSELL",
                    details={"product_id": producto, "warehouse_id": almacen,
                             "balance": str(saldo), "stations": sorted(set(estaciones))})

    def _open_shift(self, fact) -> None:
        fila = cash_shift_row(fact)
        self._repo.open_cash_shift(fila)
        if not fila["register_id"]:
            return
        otros = self._repo.overlapping_open_shifts(
            register_id=fila["register_id"], shift_id=fila["shift_id"],
            opened_at=fila["opened_at"])
        if otros:
            self._repo.add_conflict(
                event_id=fact["event_id"], kind="DOUBLE_OPEN_SHIFT",
                details={"register_id": fila["register_id"], "shift_id": fila["shift_id"],
                         "other_shift_ids": sorted(str(o["shift_id"]) for o in otros),
                         "stations": sorted({str(fila["station_id"]),
                                             *(str(o["station_id"]) for o in otros)})})

    def _sale_status(self, fact, status: str) -> None:
        if not self._repo.set_sale_status(sale_id=fact["aggregate_id"], status=status,
                                          event_id=fact["event_id"]):
            raise ProjectionDependencyMissing(f"la venta {fact['aggregate_id']} no está proyectada")

    def _close_shift(self, fact) -> None:
        p = fact["payload"]
        turno = p.get("shift_id") or fact["aggregate_id"]
        if not self._repo.close_cash_shift(shift_id=turno,
                                           closed_at=p.get("closed_at") or fact["occurred_at"],
                                           z_cut_id=p.get("z_cut_id")):
            raise ProjectionDependencyMissing(f"el turno {turno} no está proyectado")

    def _in_order(self, kind: str, key: str, fact) -> None:
        """Un hecho más viejo del MISMO agregado y la MISMA estación no pisa al
        último proyectado. Sin versión o de otra estación, no hay orden aquí."""
        version = fact.get("aggregate_version")
        previo = self._repo.last_projected_event(kind, str(key))
        if previo is None or version is None:
            return
        mismo = (str(previo["station_id"]) == str(fact["station_id"])
                 and str(previo["aggregate_type"]) == str(fact.get("aggregate_type"))
                 and str(previo["aggregate_id"]) == str(fact["aggregate_id"]))
        if mismo and int(previo["aggregate_version"]) >= int(version):
            raise ProjectionSuperseded(
                f"versión {version} ≤ {previo['aggregate_version']} ya proyectada")

    def _credit(self, fact) -> None:
        fila = credit_account_row(fact)
        self._in_order("credit_account", fila["profile_id"], fact)
        self._repo.upsert_credit_account(fila)

    def _loyalty(self, fact) -> None:
        fila = loyalty_transaction_row(fact)
        self._in_order("loyalty_transaction", fila["transaction_id"], fact)
        self._repo.upsert_loyalty_transaction(fila)

    def _org_unit(self, fact) -> None:
        fila = org_unit_row(fact)
        self._in_order("org_unit", fila["unit_id"], fact)
        self._repo.upsert_org_unit(fila)

    def _security(self, fact) -> None:
        """Una versión nueva del agregado, vigente desde el cambio.

        * Más vieja que la última proyectada de la misma estación → SUPERSEDED.
        * Asignación cuyo usuario o rol aún no tiene versión → DEPENDENCY_MISSING
          (se reintenta sola cuando llegue).
        * Concurrencia (DV3): si DESPUÉS de la versión sobre la que se hizo el
          cambio (`base_event_id`) hay versiones de OTRA estación, el cambio se
          hizo sin verlas: conflicto `SECURITY_CONCURRENT_CHANGE` y la versión
          vigente es la más restrictiva de las dos (`merge_restrictive`). Si la
          foto es idéntica a la vigente no hay nada que resolver.
        * Mismo nombre de usuario o de rol propio con otro id →
          `SECURITY_IDENTITY_COLLISION`; se proyecta igual, sin fusionar (D3).
        """
        fila = security_rows(fact)
        kind, agregado, foto = fila["kind"], fila["aggregate_id"], fila["snapshot"]
        versiones = list(self._repo.security_versions(kind, agregado))
        if any(str(v["event_id"]) == str(fila["event_id"]) for v in versiones):
            return   # el mismo hecho ya abrió su versión
        version = fact.get("aggregate_version")
        propias = [int(v["source_version"]) for v in versiones
                   if str(v["source_station_id"]) == fila["station_id"]
                   and v.get("source_version") is not None]
        if version is not None and propias and max(propias) >= int(version):
            raise ProjectionSuperseded(
                f"versión {version} ≤ {max(propias)} ya proyectada de esta estación")
        if kind == ROLE_ASSIGNMENT:
            faltan = [f"{k.lower()} {i}" for k, i in ((USER, foto.user_id), (ROLE, foto.role_id))
                      if self._repo.current_security_version(k, i) is None]
            if faltan:
                raise ProjectionDependencyMissing(
                    f"la asignación {agregado} nombra {', '.join(faltan)} sin versión")
        vigente = versiones[-1] if versiones else None
        desde = fila["effective_from"]
        restrictiva = False
        if vigente is not None:
            # Dos versiones del mismo agregado nunca se traslapan: un reloj atrasado
            # no abre una versión antes de la vigente.
            desde = max(desde, _instant(vigente["effective_from"]))
            if self._concurrent(versiones, fila):
                actual = snapshot_from_dict(kind, vigente["snapshot"])
                if actual != foto:
                    foto = merge_restrictive(actual, foto)
                    restrictiva = True
                    self._repo.add_conflict(
                        event_id=fact["event_id"], kind=SECURITY_CONCURRENT_CHANGE,
                        details={"kind": kind, "aggregate_id": agregado,
                                 "current_event_id": str(vigente["event_id"]),
                                 "current_station_id": str(vigente["source_station_id"]),
                                 "incoming_event_id": str(fila["event_id"]),
                                 "incoming_station_id": fila["station_id"],
                                 "base_event_id": fila["base_event_id"],
                                 "baseline": fila["baseline"],
                                 "current": actual.to_dict(),
                                 "incoming": fila["snapshot"].to_dict(),
                                 "effective": foto.to_dict()})
        self._identity(kind, foto, vigente, fact)
        self._repo.append_security_version({
            "kind": kind, "aggregate_id": agregado, "event_id": fila["event_id"],
            "source_station_id": fila["station_id"],
            "source_version": None if version is None else int(version),
            "effective_from": desde, "snapshot": foto.to_dict(), "restrictive": restrictiva})

    @staticmethod
    def _concurrent(versiones: list, fila: dict) -> bool:
        base = fila["base_event_id"]
        posicion = next((i for i, v in enumerate(versiones)
                         if base and str(v["event_id"]) == str(base)), -1)
        return any(str(v["source_station_id"]) != fila["station_id"]
                   for v in versiones[posicion + 1:])

    def _identity(self, kind: str, foto, vigente, fact) -> None:
        nombre = _identity_name(foto)
        if not nombre:
            return
        if kind == ROLE and foto.role_id in _SYSTEM_ROLE_IDS:
            return   # mismo UUID en toda instalación: no hay ambigüedad
        if vigente is not None and _identity_name(
                snapshot_from_dict(kind, vigente["snapshot"])).lower() == nombre.lower():
            return   # el nombre no cambió: el choque, si lo hay, ya se avisó
        otros = [o for o in self._repo.security_identity_by_name(kind, nombre)
                 if str(o["aggregate_id"]) != foto.aggregate_id]
        if otros:
            self._repo.add_conflict(
                event_id=fact["event_id"], kind=SECURITY_IDENTITY_COLLISION,
                details={"kind": kind, "name": nombre, "aggregate_id": foto.aggregate_id,
                         "station_id": str(fact["station_id"]),
                         "existing": [{"aggregate_id": str(o["aggregate_id"]),
                                       "station_id": str(o.get("source_station_id") or "")}
                                      for o in otros]})

    def run_once(self, *, limit: int = 500, retry_errors: bool = False) -> ProjectionRun:
        hechos = proyectados = saltados = errores = 0
        for hecho in self._repo.pending_facts(projector=PROJECTOR, limit=limit,
                                              retry_errors=retry_errors):
            hechos += 1
            manejador = self._handlers.get(hecho["event_type"])
            if manejador is None:
                self._repo.log(event_id=hecho["event_id"], projector=PROJECTOR,
                               status="SKIPPED", error=None)
                saltados += 1
                continue
            try:
                with self._repo.savepoint():
                    manejador(hecho)
                    self._repo.log(event_id=hecho["event_id"], projector=PROJECTOR,
                                   status="OK", error=None)
                proyectados += 1
            except ProjectionSuperseded as exc:
                self._repo.log(event_id=hecho["event_id"], projector=PROJECTOR,
                               status="SKIPPED", error=str(exc)[:500])
                saltados += 1
            except ProjectionDependencyMissing as exc:
                # El motivo EMPIEZA con DEPENDENCY_MISSING: así lo reconoce
                # `pending_facts` para reintentarlo en la siguiente corrida.
                self._repo.log(event_id=hecho["event_id"], projector=PROJECTOR,
                               status="ERROR", error=str(exc)[:500])
                errores += 1
            except Exception as exc:   # visible y sin trabar a los siguientes
                logger.warning("proyección: %s %s falló: %s", hecho["event_type"],
                               hecho["event_id"], exc)
                self._repo.log(event_id=hecho["event_id"], projector=PROJECTOR,
                               status="ERROR", error=f"{type(exc).__name__}: {exc}"[:500])
                errores += 1
        self._repo.commit()
        return ProjectionRun(proyectados, saltados, errores)


__all__ = ["CentralProjectionRepository", "CentralProjector", "DEPENDENCY_MISSING", "PROJECTOR",
           "SECURITY_CONCURRENT_CHANGE", "SECURITY_EVENT_KINDS", "SECURITY_IDENTITY_COLLISION",
           "security_assignment_rows", "security_role_rows", "security_rows",
           "security_user_rows",
           "ProjectionDependencyMissing", "ProjectionError", "ProjectionSuperseded", "SUPERSEDED",
           "ProjectionRun", "cash_cut_row", "cash_movement_row", "cash_reversal_row",
           "ORG_UNIT_EVENTS", "cash_shift_row", "credit_account_row", "journal_rows",
           "loyalty_transaction_row", "org_unit_row",
           "sale_return_row", "sale_rows", "stock_rows"]
