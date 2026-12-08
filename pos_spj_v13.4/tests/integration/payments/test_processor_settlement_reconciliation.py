"""SDLC-PAY-019 — conciliación de liquidaciones de Mercado Pago.

Cada cobro con el procesador recorre CAPTURED → AWAITING_SETTLEMENT → SETTLED →
RECONCILED; las excepciones se apartan a revisión. El reporte es el CSV de
liquidación (decisión del responsable 2026-11-02); nunca se llama a la API.
"""
from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest

from backend.application.payments.settlement import (
    ImportProcessorSettlementReportUseCase,
    ProcessorSettlementReportQuery,
    ReconcileProcessorPayoutUseCase,
    ResolveSettlementExceptionUseCase,
    SettlementReportAlreadyImportedError,
)
from backend.application.use_cases.finance.settle_processor_payout_use_case import (
    SettleProcessorPayoutUseCase,
)
from backend.domain.payments.exceptions import PaymentDomainError
from backend.infrastructure.payments.mercado_pago_settlement_report_reader import (
    read_settlement_report,
)
from backend.shared.ids import new_uuid
from tests.integration.test_sales_checkout_settles_everything import conn as _base  # noqa: F401

_M486 = importlib.import_module("migrations.standalone.486_processor_settlement_reconciliation")

BRANCH = new_uuid()
CASHIER = new_uuid()
STATION = new_uuid()
SESSION = new_uuid()

_HEADER = ("SOURCE_ID,EXTERNAL_REFERENCE,TRANSACTION_TYPE,TRANSACTION_AMOUNT,FEE_AMOUNT,"
           "SETTLEMENT_NET_AMOUNT,TRANSACTION_CURRENCY,TRANSACTION_DATE,SETTLEMENT_DATE,"
           "POS_ID,STORE_ID\n")


@pytest.fixture
def conn(_base):  # noqa: F811
    _M486.run(_base)
    return _base


def _venta(conn, *, monto="100.00", referencia="MP-1", metodo="MERCADO_PAGO",
           status="COMPLETED", fecha="2026-11-20T10:00:00+00:00") -> str:
    sale_id, pago = new_uuid(), new_uuid()
    conn.execute(
        "INSERT INTO sales (id, branch_id, cashier_user_id, operation_id, status, workstation_id,"
        " cash_session_id, created_at, completed_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (sale_id, BRANCH, CASHIER, new_uuid(), status, STATION, SESSION, fecha, fecha))
    conn.execute(
        "INSERT INTO sale_payments (id, sale_id, method, amount, reference, captured_by_user_id,"
        " captured_at) VALUES (?,?,?,?,?,?,?)",
        (pago, sale_id, metodo, monto, referencia, CASHIER, fecha))
    conn.commit()
    return pago


def _csv(*rows: str) -> bytes:
    return (_HEADER + "".join(r + "\n" for r in rows)).encode("utf-8")


def _importar(conn, content: bytes, **kw):
    report = read_settlement_report(content, file_name="liquidacion.csv")
    return ImportProcessorSettlementReportUseCase().execute(
        conn, report=report, operation_id=kw.pop("operation_id", new_uuid()),
        imported_by="tesorero", **kw)


def _estado(conn, sale_payment_id):
    return conn.execute("SELECT status, detail, settled_net, settled_fee FROM processor_captures"
                        " WHERE sale_payment_id=?", (sale_payment_id,)).fetchone()


def test_cobro_liquidado_recorre_el_ciclo_hasta_conciliado(conn):
    pago = _venta(conn, monto="1000.00", referencia="MP-1")
    r = _importar(conn, _csv("MP-1,,SETTLEMENT,1000.00,-40.60,959.40,MXN,2026-11-20,"
                             "2026-12-01,POS-9,STORE-1"))
    assert r["new_captures"] == 1
    estado = _estado(conn, pago)
    assert estado["status"] == "SETTLED"
    assert Decimal(estado["settled_net"]) == Decimal("959.40")
    assert Decimal(estado["settled_fee"]) == Decimal("40.60")
    capture_id = conn.execute("SELECT id FROM processor_captures WHERE sale_payment_id=?",
                              (pago,)).fetchone()[0]

    # Tesorería registra el depósito con su asiento balanceado (PAY-018) …
    banco = conn.execute("SELECT id FROM treasury_accounts WHERE account_type='BANK'"
                         ).fetchone()[0]
    op = new_uuid()
    SettleProcessorPayoutUseCase().execute(
        conn, bank_treasury_account_id=banco, gross_amount="1000", known_fee="35.00",
        known_fee_vat="5.60", settlement_date=date(2026, 12, 1), operation_id=op,
        created_by="tesorero", reference="MP-LIQ-1")
    # … y sólo entonces el cobro queda conciliado contra ESE depósito.
    out = ReconcileProcessorPayoutUseCase().execute(
        conn, capture_ids=[capture_id], payout_operation_id=op, actor="tesorero")
    assert out["net"] == "959.40"
    assert _estado(conn, pago)["status"] == "RECONCILED"
    # Repetir la conciliación no hace nada nuevo.
    assert ReconcileProcessorPayoutUseCase().execute(
        conn, capture_ids=[capture_id], payout_operation_id=op, actor="tesorero")["replayed"]


def test_no_concilia_si_el_neto_no_es_el_deposito(conn):
    pago = _venta(conn, monto="500.00", referencia="MP-2")
    _importar(conn, _csv("MP-2,,SETTLEMENT,500.00,20.00,480.00,MXN,2026-11-20,2026-12-01,,"))
    capture_id = conn.execute("SELECT id FROM processor_captures WHERE sale_payment_id=?",
                              (pago,)).fetchone()[0]
    with pytest.raises(PaymentDomainError, match="Tesorería no tiene"):
        ReconcileProcessorPayoutUseCase().execute(
            conn, capture_ids=[capture_id], payout_operation_id=new_uuid(), actor="t")
    banco = conn.execute("SELECT id FROM treasury_accounts WHERE account_type='BANK'"
                         ).fetchone()[0]
    op = new_uuid()
    SettleProcessorPayoutUseCase().execute(
        conn, bank_treasury_account_id=banco, gross_amount="1000", known_fee="10.00",
        known_fee_vat="1.60", settlement_date=date(2026, 12, 1), operation_id=op,
        created_by="tesorero")
    with pytest.raises(PaymentDomainError, match="suman 480.00"):
        ReconcileProcessorPayoutUseCase().execute(
            conn, capture_ids=[capture_id], payout_operation_id=op, actor="t")
    assert _estado(conn, pago)["status"] == "SETTLED"


def test_excepciones_se_apartan_sin_inventar_datos(conn):
    sin_comision = _venta(conn, referencia="MP-FEE")
    distinto = _venta(conn, monto="250.00", referencia="MP-AMT")
    parcial = _venta(conn, monto="300.00", referencia="MP-REF")
    total = _venta(conn, monto="80.00", referencia="MP-FULL")
    contracargo = _venta(conn, monto="90.00", referencia="MP-CB")
    dup_a = _venta(conn, referencia="MP-DUP")
    dup_b = _venta(conn, referencia="MP-DUP")
    faltante = _venta(conn, referencia="MP-MISSING", fecha="2026-11-01T10:00:00+00:00")
    reciente = _venta(conn, referencia="MP-RECENT", fecha="2026-11-30T10:00:00+00:00")
    _venta(conn, referencia="MP-CASH", metodo="CASH")
    _venta(conn, referencia="MP-CANCEL", status="CANCELLED")

    r = _importar(conn, _csv(
        "MP-FEE,,SETTLEMENT,100.00,,,MXN,2026-11-20,2026-12-01,,",
        "MP-AMT,,SETTLEMENT,200.00,8.00,192.00,MXN,2026-11-20,2026-12-01,,",
        "MP-REF,,REFUND,-100.00,0,-100.00,MXN,2026-11-21,2026-12-01,,",
        "MP-FULL,,REFUND,-80.00,0,-80.00,MXN,2026-11-21,2026-12-01,,",
        "MP-CB,,CHARGEBACK,-90.00,0,-90.00,MXN,2026-11-22,2026-12-01,,",
        "MP-DUP,,SETTLEMENT,100.00,4.00,96.00,MXN,2026-11-20,2026-12-01,,",
        "MP-GHOST,,SETTLEMENT,70.00,3.00,67.00,MXN,2026-11-20,2026-12-01,,",
        ",,WITHDRAWAL,-1000.00,,,MXN,2026-11-25,2026-12-01,,",
    ), missing_cutoff=date(2026, 11, 15))

    assert r["new_captures"] == 9          # efectivo y venta cancelada no entran
    assert r["unmatched_lines"] == 2       # el renglón fantasma y el duplicado
    assert [s for _, s in r["skipped_rows"]] == ["WITHDRAWAL"]
    assert _estado(conn, sin_comision)["status"] == "UNKNOWN_FEE"
    assert _estado(conn, sin_comision)["settled_fee"] is None      # no se inventa 0
    assert _estado(conn, distinto)["status"] == "SETTLEMENT_MISMATCH"
    assert _estado(conn, parcial)["status"] == "PARTIAL_REFUND"
    assert _estado(conn, total)["status"] == "MANUAL_REVIEW_REQUIRED"
    assert _estado(conn, contracargo)["detail"] == "chargeback"
    assert _estado(conn, dup_a)["status"] == _estado(conn, dup_b)["status"] \
        == "DUPLICATE_REFERENCE"
    assert _estado(conn, faltante)["status"] == "MISSING_PROVIDER_TRANSACTION"
    assert _estado(conn, reciente)["status"] == "AWAITING_SETTLEMENT"


def test_el_mismo_archivo_no_se_importa_dos_veces(conn):
    _venta(conn, referencia="MP-1")
    contenido = _csv("MP-1,,SETTLEMENT,100.00,4.00,96.00,MXN,2026-11-20,2026-12-01,,")
    op = new_uuid()
    primero = _importar(conn, contenido, operation_id=op)
    assert _importar(conn, contenido, operation_id=op)["import_id"] == primero["import_id"]
    with pytest.raises(SettlementReportAlreadyImportedError):
        _importar(conn, contenido)
    fila = conn.execute("SELECT file_sha256, rows_read FROM processor_settlement_imports"
                        ).fetchone()
    assert len(fila[0]) == 64 and fila[1] == 1


def test_un_renglon_ilegible_detiene_la_importacion(conn):
    with pytest.raises(PaymentDomainError, match="Renglón 2"):
        read_settlement_report(_csv("MP-1,,SETTLEMENT,abc,1,1,MXN,2026-11-20,2026-12-01,,"))
    with pytest.raises(PaymentDomainError, match="faltan columnas"):
        read_settlement_report(b"FECHA,IMPORTE\n2026-11-20,10\n")


def test_revision_manual_de_una_excepcion(conn):
    pago = _venta(conn, referencia="MP-FEE")
    _importar(conn, _csv("MP-FEE,,SETTLEMENT,100.00,,,MXN,2026-11-20,2026-12-01,,"))
    capture_id = conn.execute("SELECT id FROM processor_captures WHERE sale_payment_id=?",
                              (pago,)).fetchone()[0]
    with pytest.raises(PaymentDomainError, match="nota"):
        ResolveSettlementExceptionUseCase().execute(
            conn, capture_id=capture_id, target="AWAITING_SETTLEMENT", note=" ", actor="t")
    out = ResolveSettlementExceptionUseCase().execute(
        conn, capture_id=capture_id, target="AWAITING_SETTLEMENT",
        note="MP reenviará el reporte con comisión", actor="tesorero")
    assert out == {"capture_id": capture_id, "from": "UNKNOWN_FEE", "to": "AWAITING_SETTLEMENT"}
    fila = conn.execute("SELECT resolved_by, resolution_note FROM processor_captures WHERE id=?",
                        (capture_id,)).fetchone()
    assert fila[0] == "tesorero" and "reenviará" in fila[1]


def test_reporte_por_dimensiones_y_alcance(conn):
    _venta(conn, monto="100.00", referencia="MP-A")
    _venta(conn, monto="50.00", referencia="MP-B")
    _importar(conn, _csv("MP-A,,SETTLEMENT,100.00,4.00,96.00,MXN,2026-11-20,2026-12-01,P1,"))
    filas = ProcessorSettlementReportQuery().summarize(
        conn, group_by=("branch", "cashier", "status", "settlement_date", "terminal"))
    por_estado = {f["status"]: f for f in filas}
    assert por_estado["SETTLED"]["net"] == Decimal("96.00")
    assert por_estado["SETTLED"]["terminal"] == "P1"
    assert por_estado["AWAITING_SETTLEMENT"]["captured"] == Decimal("50.00")
    assert ProcessorSettlementReportQuery().summarize(
        conn, group_by=("branch",), branch_ids=(new_uuid(),)) == []
    with pytest.raises(ValueError):
        ProcessorSettlementReportQuery().summarize(conn, group_by=("1;DROP TABLE x",))


def test_reembolso_tardio_de_un_cobro_conciliado_va_a_revision(conn):
    pago = _venta(conn, monto="100.00", referencia="MP-LATE")
    _importar(conn, _csv("MP-LATE,,SETTLEMENT,100.00,4.00,96.00,MXN,2026-11-20,2026-12-01,,"))
    conn.execute("UPDATE processor_captures SET status='RECONCILED' WHERE sale_payment_id=?",
                 (pago,))
    conn.commit()
    _importar(conn, _csv("MP-LATE,,REFUND,-40.00,0,-40.00,MXN,2026-12-02,2026-12-03,,"))
    assert _estado(conn, pago)["status"] == "MANUAL_REVIEW_REQUIRED"


def test_un_deposito_no_se_concilia_dos_veces_con_otros_cobros(conn):
    """Revisión del lote: dos cobros con el mismo neto no pueden colgarse del
    MISMO depósito en dos conciliaciones distintas (el dinero se contaría dos
    veces)."""
    a = _venta(conn, monto="500.00", referencia="MP-A")
    b = _venta(conn, monto="500.00", referencia="MP-B")
    _importar(conn, _csv(
        "MP-A,,SETTLEMENT,500.00,20.00,480.00,MXN,2026-11-20,2026-12-01,,",
        "MP-B,,SETTLEMENT,500.00,20.00,480.00,MXN,2026-11-20,2026-12-01,,"))
    ids = {p: conn.execute("SELECT id FROM processor_captures WHERE sale_payment_id=?",
                           (p,)).fetchone()[0] for p in (a, b)}
    banco = conn.execute("SELECT id FROM treasury_accounts WHERE account_type='BANK'"
                         ).fetchone()[0]
    op = new_uuid()
    SettleProcessorPayoutUseCase().execute(
        conn, bank_treasury_account_id=banco, gross_amount="500", known_fee="17.24",
        known_fee_vat="2.76", settlement_date=date(2026, 12, 1), operation_id=op,
        created_by="tesorero")
    ReconcileProcessorPayoutUseCase().execute(
        conn, capture_ids=[ids[a]], payout_operation_id=op, actor="t")
    with pytest.raises(PaymentDomainError, match="ya está conciliado"):
        ReconcileProcessorPayoutUseCase().execute(
            conn, capture_ids=[ids[b]], payout_operation_id=op, actor="t")
    assert _estado(conn, b)["status"] == "SETTLED"
