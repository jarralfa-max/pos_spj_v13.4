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
    assert r["fee_difference_journal_entry_id"] is None   # sin tarifa: no hay estimación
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


def test_real_fee_is_mandatory_tariff_only_estimates(conn):
    """Fase C: la tarifa sólo estima; sin la comisión real no se liquida."""
    with pytest.raises(FinanceDomainError, match="comisión real"):
        _liquidar(conn, tariff=ProcessorFeeTariff(percent=Decimal("3.49")))
    with pytest.raises(FinanceDomainError, match="comisión real"):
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



# ── Fase C (respuesta del 2026-12-01): tarifa por medio y plazo; diferencia aparte ──

def _poner_valor(conn, clave, valor):
    """Guarda un valor GLOBAL por el mismo camino que Parámetros (gobernado)."""
    from backend.application.settings.catalog import sync_configuration_catalog
    from backend.application.settings.governance import GovernedSettingsWriter
    from backend.infrastructure.db.schema.settings_schema import create_settings_schema

    from backend.infrastructure.db.schema.configuracion_security_schema import (
        create_configuracion_security_schema,
    )
    create_settings_schema(conn)
    create_configuracion_security_schema(conn)
    sync_configuration_catalog(conn)
    GovernedSettingsWriter(conn).stage({clave: valor}, actor_user_id=new_uuid(),
                                       reason="prueba", operation_id=new_uuid())
    conn.commit()


def test_tariff_table_is_per_method_and_release_term():
    from backend.domain.finance.services.processor_fee_tariff import (
        ProcessorTariffError, parse_tariff_table, tariff_for,
    )
    tabla = parse_tariff_table({"POINT": {"0": {"percent": "3.49"},
                                          "14": {"percent": "2.89", "fixed": "1"}},
                                "qr": {"0": {"percent": "3.49", "vat_percent": "16"}}})
    assert tariff_for(tabla, "POINT", 0).percent == Decimal("3.49")
    assert tariff_for(tabla, "POINT", 14).fixed == Decimal("1")
    assert tariff_for(tabla, "QR", 0) is not None
    assert tariff_for(tabla, "PAYMENT_LINK", 0) is None    # sin tarifa: no se inventa
    assert tariff_for(tabla, "POINT", 7) is None           # ni se aproxima con otro plazo
    assert parse_tariff_table({}) == {}
    for malo in ({"TARJETA": {"0": {"percent": "1"}}}, {"QR": {"pronto": {"percent": "1"}}},
                 {"QR": {"0": {"fixed": "1"}}}, {"QR": {"0": {"percent": 3.49}}},
                 {"QR": {"0": {"percent": "-1"}}}):
        with pytest.raises(ProcessorTariffError):
            parse_tariff_table(malo)


def test_difference_between_real_and_estimated_fee_goes_in_its_own_entry(conn):
    import json
    _venta(conn)
    tarifa = ProcessorFeeTariff(percent=Decimal("3.49"), vat_percent=Decimal("16"))
    # estimada 34.90 + IVA 5.58; real del reporte 35.00 + IVA 5.60
    r = _liquidar(conn, tariff=tarifa, known_fee="35.00", known_fee_vat="5.60",
                  reference="MP-LIQ-2")
    assert (r["fee"], r["fee_vat"], r["net"]) == ("35.00", "5.60", "959.40")
    assert (r["estimated_fee"], r["estimated_fee_vat"]) == ("34.90", "5.58")
    assert (r["fee_difference"], r["fee_vat_difference"]) == ("0.10", "0.02")
    liquidacion = _lineas(conn, r["journal_entry_id"])
    assert liquidacion == {"1110": (Decimal("959.40"), Decimal("0.00")),   # depósito real
                           "6140": (Decimal("34.90"), Decimal("0.00")),
                           "1170": (Decimal("5.58"), Decimal("0.00")),
                           "1115": (Decimal("0.00"), Decimal("999.88"))}
    diferencia = _lineas(conn, r["fee_difference_journal_entry_id"])
    assert diferencia == {"6140": (Decimal("0.10"), Decimal("0.00")),
                          "1170": (Decimal("0.02"), Decimal("0.00")),
                          "1115": (Decimal("0.00"), Decimal("0.12"))}
    assert _saldo(conn, "1115") == Decimal("0")          # se salda por el bruto
    assert _saldo(conn, "6140") == Decimal("35.00")      # la comisión termina en la real
    # Rastro: auditoría con lo estimado, lo real y la diferencia.
    columnas = [c[1] for c in conn.execute("PRAGMA table_info(finance_audit_log)")]
    campo = "after_json" if "after_json" in columnas else "after_state"
    auditoria = conn.execute(f"SELECT {campo} FROM finance_audit_log"
                             " WHERE entity_type='treasury_movement'").fetchone()[0]
    assert json.loads(auditoria)["fee_difference"] == "0.10"
    assert json.loads(auditoria)["fee_difference_journal_entry_id"] == \
        r["fee_difference_journal_entry_id"]


def test_lower_real_fee_credits_the_difference(conn):
    _venta(conn)
    r = _liquidar(conn, tariff=ProcessorFeeTariff(percent=Decimal("3.49")),
                  known_fee="30.00", known_fee_vat="4.80")
    diferencia = _lineas(conn, r["fee_difference_journal_entry_id"])
    assert diferencia == {"6140": (Decimal("0.00"), Decimal("4.90")),
                          "1170": (Decimal("0.00"), Decimal("0.78")),
                          "1115": (Decimal("5.68"), Decimal("0.00"))}
    assert _saldo(conn, "1115") == Decimal("0") and _saldo(conn, "6140") == Decimal("30.00")


def test_exact_estimate_posts_no_difference_entry(conn):
    r = _liquidar(conn, tariff=ProcessorFeeTariff(percent=Decimal("3.49")),
                  known_fee="34.90", known_fee_vat="5.58")
    assert r["fee_difference"] == "0.00"
    assert r["fee_difference_journal_entry_id"] is None


def test_configured_tariff_by_method_and_term_is_used(conn):
    from backend.application.settings.catalog import sync_configuration_catalog
    from backend.application.use_cases.finance.settle_processor_payout_use_case import (
        estimating_tariff,
    )
    from backend.infrastructure.db.schema.settings_schema import create_settings_schema
    create_settings_schema(conn)
    sync_configuration_catalog(conn)
    definicion = conn.execute("SELECT value_type FROM configuration_definitions"
                              " WHERE key='payments.processor_fee_tariffs'").fetchone()
    assert definicion is not None and definicion[0] == "JSON_SCHEMA"
    assert estimating_tariff(conn, collection_method="POINT", release_days=0) is None
    _poner_valor(conn, "payments.processor_fee_tariffs",
                 {"POINT": {"0": {"percent": "3.49"}}, "QR": {"14": {"percent": "2.50"}}})
    assert estimating_tariff(conn, collection_method="POINT",
                             release_days=0).percent == Decimal("3.49")
    assert estimating_tariff(conn, collection_method="QR", release_days=0) is None
    r = _liquidar(conn, collection_method="QR", release_days=14, known_fee="25.00",
                  known_fee_vat="4.00")
    assert (r["estimated_fee"], r["collection_method"], r["release_days"]) == (
        "25.00", "QR", 14)
    assert r["fee_difference_journal_entry_id"] is None


def test_legacy_general_tariff_keys_still_estimate(conn):
    from backend.application.use_cases.finance.settle_processor_payout_use_case import (
        estimating_tariff,
    )
    _poner_valor(conn, "payments.processor_fee_percent", Decimal("3.00"))
    tarifa = estimating_tariff(conn, collection_method="POINT", release_days=0)
    assert tarifa is not None and tarifa.percent == Decimal("3.00")


def test_migration_484_registers_the_tariff_table_parameter(conn):
    from backend.infrastructure.db.schema.settings_schema import create_settings_schema
    create_settings_schema(conn)
    conn.execute("DELETE FROM configuration_definitions"
                 " WHERE key='payments.processor_fee_tariffs'")
    conn.commit()
    modulo = importlib.import_module("migrations.standalone.484_processor_fee_tariffs")
    modulo.run(conn)
    modulo.run(conn)
    assert conn.execute("SELECT COUNT(*) FROM configuration_definitions"
                        " WHERE key='payments.processor_fee_tariffs'").fetchone()[0] == 1
    from backend.infrastructure.db.migrations.engine import MIGRATIONS
    assert any(str(getattr(m, "version", "")) in ("484", "0484") for m in MIGRATIONS)
