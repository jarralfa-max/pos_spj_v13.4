"""SDLC-PAY-004 → SDLC-PAY-018 (decisión del responsable 2026-12-01).

* La liquidación del procesador es UN asiento balanceado: Debe 6140 comisión, Debe
  1170 IVA de la comisión, Debe 1110 depósito neto; Haber 1115 bruto. El ingreso no
  se vuelve a reconocer.
* Los cobros con procesador que quedaron en la 1120 se trasladan a la 1115 con un
  ajuste balanceado (migración 482), sin tocar los renglones originales.
"""
from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest

from backend.application.event_handlers.finance import sale_completed_handler as venta_mod
from backend.application.event_handlers.finance.sale_completed_handler import SaleCompletedHandler
from backend.application.use_cases.finance.reclassify_processor_clearing_use_case import (
    ReclassifyProcessorClearingUseCase,
    processor_balances_in_clearing,
)
from backend.application.use_cases.finance.settle_processor_payout_use_case import (
    ProcessorFeeTariff,
    SettleProcessorPayoutUseCase,
)
from backend.domain.finance.exceptions import FinanceDomainError
from backend.shared.ids import new_uuid
from tests.integration.test_sales_checkout_settles_everything import conn  # noqa: F401

HOY = date(2026, 12, 1)


def _treasury(conn, tipo):
    return conn.execute("SELECT id FROM treasury_accounts WHERE account_type=?",
                        (tipo,)).fetchone()[0]


def _saldo(conn, codigo):
    fila = conn.execute(
        "SELECT COALESCE(SUM(CAST(l.debit_amount AS REAL)),0) - COALESCE(SUM(CAST(l.credit_amount"
        " AS REAL)),0) FROM journal_lines l JOIN accounts a ON a.id=l.account_id"
        " WHERE a.code=?", (codigo,)).fetchone()
    return Decimal(str(round(fila[0], 2)))


def _lineas(conn, journal_entry_id):
    return {r[0]: (Decimal(r[1]), Decimal(r[2])) for r in conn.execute(
        "SELECT a.code, l.debit_amount, l.credit_amount FROM journal_lines l"
        " JOIN accounts a ON a.id=l.account_id WHERE l.journal_entry_id=?",
        (journal_entry_id,))}


def _venta(conn, monto="1000"):
    SaleCompletedHandler(conn).handle({
        "event_id": new_uuid(), "operation_id": new_uuid(), "branch_id": None,
        "occurred_at": "2026-12-01", "sale_id": new_uuid(), "folio": "V-1",
        "gross_total": monto, "discount_total": "0", "net_total": monto, "tax_total": "0",
        "settlements": [{"type": "PAYMENT_PROCESSOR", "amount": monto}]})


def _liquidar(conn, **extra):
    datos = dict(bank_treasury_account_id=_treasury(conn, "BANK"), gross_amount="1000",
                 settlement_date=HOY, operation_id=new_uuid(), created_by="tesorero")
    datos.update(extra)
    return SettleProcessorPayoutUseCase().execute(conn, **datos)


def test_known_fee_settlement_is_one_balanced_entry_without_revenue(conn):
    _venta(conn)
    ingreso_antes = _saldo(conn, "4101")
    r = _liquidar(conn, known_fee="35.00", known_fee_vat="5.60", reference="MP-LIQ-1")
    lineas = _lineas(conn, r["journal_entry_id"])
    assert lineas == {"1110": (Decimal("959.40"), Decimal("0.00")),
                      "6140": (Decimal("35.00"), Decimal("0.00")),
                      "1170": (Decimal("5.60"), Decimal("0.00")),
                      "1115": (Decimal("0.00"), Decimal("1000.00"))}
    assert r["fee_source"] == "KNOWN"
    assert _saldo(conn, "1115") == Decimal("0")          # la venta y su liquidación se saldan
    assert _saldo(conn, "4101") == ingreso_antes         # el ingreso no se reconoce otra vez
    auditoria = conn.execute("SELECT COUNT(*) FROM finance_audit_log WHERE entity_type="
                             "'treasury_movement'").fetchone()[0]
    assert auditoria == 1


def test_estimated_fee_comes_from_configured_tariff(conn):
    r = _liquidar(conn, tariff=ProcessorFeeTariff(percent=Decimal("3.49"),
                                                  vat_percent=Decimal("16")))
    assert (r["fee"], r["fee_vat"], r["net"], r["fee_source"]) == (
        "34.90", "5.58", "959.52", "ESTIMATED")
    lineas = _lineas(conn, r["journal_entry_id"])
    assert sum(d for d, _ in lineas.values()) == sum(c for _, c in lineas.values())


def test_without_tariff_or_known_fee_nothing_is_invented(conn):
    with pytest.raises(FinanceDomainError, match="tarifa"):
        _liquidar(conn, tariff=ProcessorFeeTariff(percent=Decimal("0")))
    assert conn.execute("SELECT COUNT(*) FROM treasury_movements").fetchone()[0] == 0


def test_settlement_is_idempotent(conn):
    op = new_uuid()
    uno = _liquidar(conn, operation_id=op, known_fee="10", known_fee_vat="1.60")
    dos = _liquidar(conn, operation_id=op, known_fee="10", known_fee_vat="1.60")
    assert uno["journal_entry_id"] == dos["journal_entry_id"]
    assert conn.execute("SELECT COUNT(*) FROM treasury_movements").fetchone()[0] == 1


def test_settlement_only_into_a_bank_account(conn):
    with pytest.raises(FinanceDomainError, match="bancaria"):
        _liquidar(conn, bank_treasury_account_id=_treasury(conn, "PAYMENT_PROCESSOR"),
                  known_fee="10")


def test_legacy_processor_charges_in_1120_are_reclassified_once(conn, monkeypatch):
    # Así asentaba la venta antes de 4fb14341: la tarjeta cargaba la 1120.
    puente = conn.execute("SELECT id FROM accounts WHERE code='1120'").fetchone()[0]
    monkeypatch.setattr(venta_mod, "processor_ledger_account_id", lambda uow, **_: puente)
    _venta(conn, "250")
    monkeypatch.undo()
    assert _saldo(conn, "1120") == Decimal("250")
    assert processor_balances_in_clearing(conn)

    asientos = ReclassifyProcessorClearingUseCase().execute(conn, entry_date=HOY)
    assert len(asientos) == 1
    lineas = _lineas(conn, asientos[0])
    assert lineas == {"1115": (Decimal("250.00"), Decimal("0.00")),
                      "1120": (Decimal("0.00"), Decimal("250.00"))}
    assert _saldo(conn, "1120") == Decimal("0") and _saldo(conn, "1115") == Decimal("250")
    # Segunda corrida: ya no hay saldo de procesador en la 1120.
    assert processor_balances_in_clearing(conn) == {}
    assert ReclassifyProcessorClearingUseCase().execute(conn, entry_date=HOY) == []


def test_migration_482_adds_settlement_profile_to_seeded_books(conn):
    conn.execute("DELETE FROM posting_profiles WHERE profile_key='PROCESSOR_SETTLEMENT'")
    conn.commit()
    importlib.import_module("migrations.standalone.482_processor_settlement").run(conn)
    importlib.import_module("migrations.standalone.482_processor_settlement").run(conn)
    filas = conn.execute("SELECT accounts_json FROM posting_profiles"
                         " WHERE profile_key='PROCESSOR_SETTLEMENT'").fetchall()
    assert len(filas) == 1
    r = _liquidar(conn, known_fee="10", known_fee_vat="1.60")
    assert set(_lineas(conn, r["journal_entry_id"])) == {"1110", "6140", "1170", "1115"}
