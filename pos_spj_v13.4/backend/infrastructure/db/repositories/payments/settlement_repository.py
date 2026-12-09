"""Repositorio de la conciliación de liquidaciones (SDLC-PAY-019, migración 486).

SQL parametrizado; importes como TEXT Decimal; concurrencia optimista con
`version`. Nunca confirma: la transacción es de quien lo compone.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from backend.domain.payments.exceptions import PaymentIntentConcurrencyError
from backend.domain.payments.settlement import (
    ProcessorCapture,
    ProcessorSettlementStatus,
    SettlementReportLine,
)
from backend.shared.ids import new_uuid

_COLUMNS = (
    "id", "sale_payment_id", "sale_id", "provider", "method", "reference",
    "provider_payment_id", "amount", "currency", "captured_at", "branch_id",
    "cash_session_id", "workstation_id", "cashier_user_id", "terminal_id", "status", "detail",
    "settlement_line_id", "settled_gross", "settled_fee", "settled_net", "settlement_date",
    "payout_operation_id", "resolved_by", "resolution_note", "updated_at", "version",
)
_SELECT = f"SELECT {', '.join(_COLUMNS)} FROM processor_captures"

#: Pagos de venta con el procesador que entran a la conciliación. Sólo
#: ventas cerradas (con o sin devolución): un borrador o una cancelada no se
#: liquidan.
_PROCESSOR_METHODS = ("MERCADO_PAGO",)
_CLOSED_SALE_STATUSES = ("COMPLETED", "RETURNED_PARTIALLY", "RETURNED_FULLY")

#: Dimensión del reporte → expresión SQL (lista cerrada: nunca texto del usuario).
REPORT_DIMENSIONS: dict[str, str] = {
    "branch": "c.branch_id",
    "cash_session": "c.cash_session_id",
    "workstation": "c.workstation_id",
    "cashier": "c.cashier_user_id",
    "terminal": "c.terminal_id",
    "provider": "c.provider",
    "method": "c.method",
    "status": "c.status",
    "operation_date": "substr(c.captured_at,1,10)",
    "settlement_date": "c.settlement_date",
}


def _dec(value) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


def _txt(value) -> str | None:
    return None if value is None else str(value)


class ProcessorSettlementRepository:
    def __init__(self, connection: Any) -> None:
        self._conn = connection

    # ── cobros ───────────────────────────────────────────────────────────
    def register_new_captures(self, *, provider: str = "MERCADO_PAGO") -> int:
        """Da de alta (CAPTURED) los pagos de venta con el procesador que aún no
        se siguen. Toma el id de pago del proveedor de la intención aprobada
        de esa venta cuando existe (PAY-007)."""
        has_intents = self._table("payment_intents")
        intent_join = (
            " LEFT JOIN payment_intents pi ON pi.aggregate_type='SALE'"
            " AND pi.aggregate_id=sp.sale_id AND pi.status IN ('APPROVED','REFUNDED')"
            " AND CAST(pi.amount AS NUMERIC)=CAST(sp.amount AS NUMERIC)"
            if has_intents else "")
        intent_col = "pi.provider_payment_id" if has_intents else "NULL"
        rows = self._conn.execute(
            f"SELECT sp.id, sp.sale_id, sp.method, sp.reference, {intent_col}, sp.amount,"
            " s.currency_code, sp.captured_at, s.branch_id, s.cash_session_id,"
            " s.workstation_id, sp.captured_by_user_id"
            " FROM sale_payments sp JOIN sales s ON s.id = sp.sale_id"
            f"{intent_join}"
            f" WHERE sp.method IN ({','.join('?' for _ in _PROCESSOR_METHODS)})"
            f" AND s.status IN ({','.join('?' for _ in _CLOSED_SALE_STATUSES)})"
            " AND NOT EXISTS (SELECT 1 FROM processor_captures pc"
            "                 WHERE pc.sale_payment_id = sp.id)",
            (*_PROCESSOR_METHODS, *_CLOSED_SALE_STATUSES)).fetchall()
        seen: set[str] = set()
        for r in rows:
            if r[0] in seen:
                continue
            seen.add(r[0])
            capture = ProcessorCapture(
                id=new_uuid(), sale_payment_id=r[0], sale_id=r[1], method=r[2],
                reference=_txt(r[3]), provider_payment_id=_txt(r[4]), amount=Decimal(str(r[5])),
                currency=str(r[6] or "MXN"), captured_at=str(r[7]), branch_id=_txt(r[8]),
                cash_session_id=_txt(r[9]), workstation_id=_txt(r[10]),
                cashier_user_id=_txt(r[11]), provider=provider)
            self._conn.execute(
                f"INSERT INTO processor_captures ({', '.join(_COLUMNS)})"
                f" VALUES ({', '.join('?' for _ in _COLUMNS)})", self._params(capture))
        return len(seen)

    def list_for_matching(self) -> list[ProcessorCapture]:
        """Todos menos los conciliados sin pendientes: un renglón tardío de
        reembolso o contracargo todavía debe encontrar su cobro."""
        rows = self._conn.execute(f"{_SELECT} ORDER BY captured_at, id").fetchall()
        return [self._hydrate(r) for r in rows]

    def get(self, capture_id: str) -> ProcessorCapture | None:
        row = self._conn.execute(f"{_SELECT} WHERE id=?", (capture_id,)).fetchone()
        return None if row is None else self._hydrate(row)

    def list_by_ids(self, capture_ids: list[str]) -> list[ProcessorCapture]:
        if not capture_ids:
            return []
        rows = self._conn.execute(
            f"{_SELECT} WHERE id IN ({','.join('?' for _ in capture_ids)})",
            tuple(capture_ids)).fetchall()
        return [self._hydrate(r) for r in rows]

    def ids_reconciled_to_payout(self, payout_operation_id: str) -> set[str]:
        rows = self._conn.execute(
            "SELECT id FROM processor_captures WHERE payout_operation_id=?",
            (payout_operation_id,)).fetchall()
        return {str(r[0]) for r in rows}

    def save(self, capture: ProcessorCapture) -> None:
        cols = [c for c in _COLUMNS if c not in ("id", "version")]
        values = [v for c, v in zip(_COLUMNS, self._params(capture))
                  if c not in ("id", "version")]
        cur = self._conn.execute(
            f"UPDATE processor_captures SET {', '.join(f'{c}=?' for c in cols)},"
            " version=version+1 WHERE id=? AND version=?",
            (*values, capture.id, capture.version))
        if cur.rowcount != 1:
            raise PaymentIntentConcurrencyError(
                "Otra sesión actualizó el cobro en conciliación; vuelve a consultarlo")
        capture.version += 1

    # ── importaciones ────────────────────────────────────────────────────
    def find_import(self, *, provider: str, file_sha256: str) -> dict | None:
        return self._row("SELECT * FROM processor_settlement_imports"
                         " WHERE provider=? AND file_sha256=?", (provider, file_sha256))

    def find_import_by_operation(self, operation_id: str) -> dict | None:
        return self._row("SELECT * FROM processor_settlement_imports WHERE operation_id=?",
                         (operation_id,))

    def add_import(self, data: dict) -> None:
        cols = list(data)
        self._conn.execute(
            f"INSERT INTO processor_settlement_imports ({', '.join(cols)})"
            f" VALUES ({', '.join('?' for _ in cols)})", tuple(data[c] for c in cols))

    def add_line(self, import_id: str, line: SettlementReportLine,
                 capture_id: str | None, outcome: str) -> None:
        self._conn.execute(
            "INSERT INTO processor_settlement_lines (id, import_id, row_number, record_type,"
            " source_id, external_reference, gross_amount, fee_amount, net_amount, currency,"
            " transaction_date, settlement_date, pos_id, store_id, capture_id, outcome)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (line.id, import_id, line.row_number, line.record_type.value, line.source_id,
             line.external_reference, str(line.gross_amount), _txt(line.fee_amount),
             _txt(line.net_amount), line.currency,
             line.transaction_date.isoformat() if line.transaction_date else None,
             line.settlement_date.isoformat() if line.settlement_date else None,
             line.pos_id, line.store_id, capture_id, outcome))

    # ── reportes ─────────────────────────────────────────────────────────
    def summarize(self, *, group_by: tuple[str, ...], branch_ids: tuple[str, ...] | None = None,
                  date_from: str | None = None, date_to: str | None = None) -> list[dict]:
        unknown = [d for d in group_by if d not in REPORT_DIMENSIONS]
        if unknown or not group_by:
            raise ValueError(f"Dimensiones inválidas: {unknown or 'ninguna'}")
        exprs = [f"{REPORT_DIMENSIONS[d]} AS {d}" for d in group_by]
        where, params = ["1=1"], []
        if branch_ids is not None:
            if not branch_ids:
                return []
            where.append(f"c.branch_id IN ({','.join('?' for _ in branch_ids)})")
            params.extend(branch_ids)
        if date_from:
            where.append("substr(c.captured_at,1,10) >= ?")
            params.append(date_from)
        if date_to:
            where.append("substr(c.captured_at,1,10) <= ?")
            params.append(date_to)
        rows = self._conn.execute(
            f"SELECT {', '.join(exprs)}, c.amount, c.settled_fee, c.settled_net"
            f" FROM processor_captures c WHERE {' AND '.join(where)}", tuple(params)).fetchall()
        groups: dict[tuple, dict] = {}
        n = len(group_by)
        for r in rows:
            key = tuple(r[:n])
            g = groups.setdefault(key, {**dict(zip(group_by, key)), "count": 0,
                                        "captured": Decimal("0"), "fee": Decimal("0"),
                                        "net": Decimal("0")})
            g["count"] += 1
            g["captured"] += Decimal(str(r[n]))
            g["fee"] += _dec(r[n + 1]) or Decimal("0")
            g["net"] += _dec(r[n + 2]) or Decimal("0")
        return [groups[k] for k in sorted(groups, key=lambda k: tuple(str(x) for x in k))]

    # ── mapeo ────────────────────────────────────────────────────────────
    def _table(self, name: str) -> bool:
        return self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                  (name,)).fetchone() is not None

    def _row(self, sql: str, params: tuple) -> dict | None:
        cur = self._conn.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        return dict(zip([d[0] for d in cur.description], tuple(row)))

    @staticmethod
    def _params(c: ProcessorCapture) -> tuple:
        return (
            c.id, c.sale_payment_id, c.sale_id, c.provider, c.method, c.reference,
            c.provider_payment_id, str(c.amount), c.currency, c.captured_at, c.branch_id,
            c.cash_session_id, c.workstation_id, c.cashier_user_id, c.terminal_id,
            c.status.value, c.detail, c.settlement_line_id, _txt(c.settled_gross),
            _txt(c.settled_fee), _txt(c.settled_net), c.settlement_date,
            c.payout_operation_id, c.resolved_by, c.resolution_note, c.updated_at, c.version,
        )

    @staticmethod
    def _hydrate(row) -> ProcessorCapture:
        d = dict(zip(_COLUMNS, tuple(row)))
        return ProcessorCapture(
            id=d["id"], sale_payment_id=d["sale_payment_id"], sale_id=d["sale_id"],
            amount=Decimal(str(d["amount"])), currency=d["currency"],
            captured_at=d["captured_at"], reference=d["reference"],
            provider_payment_id=d["provider_payment_id"], provider=d["provider"],
            method=d["method"], branch_id=d["branch_id"], cash_session_id=d["cash_session_id"],
            workstation_id=d["workstation_id"], cashier_user_id=d["cashier_user_id"],
            status=ProcessorSettlementStatus(d["status"]), detail=d["detail"],
            settlement_line_id=d["settlement_line_id"], settled_gross=_dec(d["settled_gross"]),
            settled_fee=_dec(d["settled_fee"]), settled_net=_dec(d["settled_net"]),
            settlement_date=d["settlement_date"], terminal_id=d["terminal_id"],
            payout_operation_id=d["payout_operation_id"], resolved_by=d["resolved_by"],
            resolution_note=d["resolution_note"], updated_at=d["updated_at"],
            version=int(d["version"] or 0))

