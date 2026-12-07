"""Lector del reporte de liquidaciones de Mercado Pago en CSV (SDLC-PAY-019).

Decisión del responsable (2026-11-02): la liquidación llega como CSV
descargado del panel de Mercado Pago. Este lector NO llama a la API.

Importación verificable, sin inventar datos:
- la huella SHA-256 del archivo tal cual se guarda con la importación, y el
  mismo archivo no se importa dos veces;
- un renglón con un dato obligatorio ilegible o vacío detiene la importación
  con su número de renglón (no se importa a medias);
- una comisión ausente queda ``None`` (se marca UNKNOWN_FEE), nunca 0;
- los renglones que no son cobros (retiros, saldos iniciales, totales) se
  cuentan como omitidos, no se descartan en silencio.

Encabezados reconocidos: los del reporte de liquidaciones (``SOURCE_ID``,
``EXTERNAL_REFERENCE``, ``TRANSACTION_TYPE``, ``TRANSACTION_AMOUNT``,
``FEE_AMOUNT``, ``SETTLEMENT_NET_AMOUNT``, ``TRANSACTION_CURRENCY``,
``TRANSACTION_DATE``, ``SETTLEMENT_DATE``, ``POS_ID``, ``STORE_ID``) y los
equivalentes del de «Dinero liberado» (``RECORD_TYPE``/``DESCRIPTION``,
``GROSS_AMOUNT``, ``MP_FEE_AMOUNT``, ``NET_CREDIT_AMOUNT``, ``DATE``).
**No verificado** contra un archivo real de la cuenta: la sesión no tuvo uno;
el primer archivo real se importa sobre una copia de la base (runbook PAY-029).
"""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from backend.domain.payments.exceptions import PaymentDomainError
from backend.domain.payments.settlement import SettlementRecordType, SettlementReportLine

_SOURCE = ("SOURCE_ID", "PAYMENT_ID", "ID_DE_OPERACION")
_EXTERNAL = ("EXTERNAL_REFERENCE", "REFERENCIA_EXTERNA")
_TYPE = ("TRANSACTION_TYPE", "RECORD_TYPE", "DESCRIPTION", "TIPO_DE_OPERACION")
_GROSS = ("TRANSACTION_AMOUNT", "GROSS_AMOUNT", "MONTO_BRUTO")
_FEE = ("FEE_AMOUNT", "MP_FEE_AMOUNT", "COMISION")
_NET = ("SETTLEMENT_NET_AMOUNT", "NET_CREDIT_AMOUNT", "MONTO_NETO")
_CURRENCY = ("TRANSACTION_CURRENCY", "SETTLEMENT_CURRENCY", "CURRENCY", "MONEDA")
_TX_DATE = ("TRANSACTION_DATE", "FECHA_DE_OPERACION")
_SETTLE_DATE = ("SETTLEMENT_DATE", "MONEY_RELEASE_DATE", "DATE", "FECHA_DE_LIBERACION")
_POS = ("POS_ID",)
_STORE = ("STORE_ID",)

_TYPE_MAP = {
    "SETTLEMENT": SettlementRecordType.SETTLEMENT,
    "PAYMENT": SettlementRecordType.SETTLEMENT,
    "RELEASE": SettlementRecordType.SETTLEMENT,
    "REFUND": SettlementRecordType.REFUND,
    "CHARGEBACK": SettlementRecordType.CHARGEBACK,
    "DISPUTE": SettlementRecordType.CHARGEBACK,
}


@dataclass(frozen=True, slots=True)
class ParsedSettlementReport:
    sha256: str
    file_name: str
    lines: tuple[SettlementReportLine, ...]
    skipped_rows: tuple[tuple[int, str], ...]


def sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _norm(header: str) -> str:
    return "_".join(str(header or "").strip().upper().replace("-", " ").split())


def _col(headers: list[str], options: tuple[str, ...]) -> int | None:
    for i, h in enumerate(headers):
        if h in options:
            return i
    return None


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return str(row[index] or "").strip()


def _decimal(text: str, row: int, name: str, *, required: bool) -> Decimal | None:
    raw = text.replace("$", "").replace(",", "").replace(" ", "")
    if not raw:
        if required:
            raise PaymentDomainError(f"Renglón {row}: falta {name}")
        return None
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise PaymentDomainError(f"Renglón {row}: {name} ilegible {text!r}") from exc


def _date(text: str, row: int, name: str) -> date | None:
    if not text:
        return None
    candidate = text[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    raise PaymentDomainError(f"Renglón {row}: {name} ilegible {text!r}")


def read_settlement_report(content: bytes, *, file_name: str = "") -> ParsedSettlementReport:
    if not content:
        raise PaymentDomainError("El archivo de liquidación está vacío")
    text = content.decode("utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        raise PaymentDomainError("El archivo de liquidación no tiene encabezados")
    headers = [_norm(h) for h in rows[0]]
    idx = {name: _col(headers, opts) for name, opts in (
        ("source", _SOURCE), ("external", _EXTERNAL), ("type", _TYPE), ("gross", _GROSS),
        ("fee", _FEE), ("net", _NET), ("currency", _CURRENCY), ("tx_date", _TX_DATE),
        ("settle_date", _SETTLE_DATE), ("pos", _POS), ("store", _STORE))}
    missing = [n for n in ("source", "type", "gross", "currency") if idx[n] is None]
    if missing:
        raise PaymentDomainError(
            "El archivo no parece un reporte de liquidación de Mercado Pago; faltan "
            "columnas: " + ", ".join(missing))

    lines: list[SettlementReportLine] = []
    skipped: list[tuple[int, str]] = []
    for number, row in enumerate(rows[1:], start=2):
        if not any(str(c or "").strip() for c in row):
            continue
        kind = _TYPE_MAP.get(_cell(row, idx["type"]).upper())
        if kind is None:
            skipped.append((number, _cell(row, idx["type"]) or "(sin tipo)"))
            continue
        source = _cell(row, idx["source"])
        if not source:
            raise PaymentDomainError(f"Renglón {number}: falta SOURCE_ID")
        currency = _cell(row, idx["currency"]).upper()
        if len(currency) != 3:
            raise PaymentDomainError(f"Renglón {number}: moneda ilegible {currency!r}")
        fee = _decimal(_cell(row, idx["fee"]), number, "la comisión", required=False)
        lines.append(SettlementReportLine(
            row_number=number, record_type=kind, source_id=source,
            external_reference=_cell(row, idx["external"]) or None,
            gross_amount=_decimal(_cell(row, idx["gross"]), number, "el bruto", required=True),
            fee_amount=abs(fee) if fee is not None else None,
            net_amount=_decimal(_cell(row, idx["net"]), number, "el neto", required=False),
            currency=currency,
            transaction_date=_date(_cell(row, idx["tx_date"]), number, "la fecha de operación"),
            settlement_date=_date(_cell(row, idx["settle_date"]), number,
                                  "la fecha de liquidación"),
            pos_id=_cell(row, idx["pos"]) or None, store_id=_cell(row, idx["store"]) or None))
    return ParsedSettlementReport(sha256_of(content), file_name, tuple(lines), tuple(skipped))
