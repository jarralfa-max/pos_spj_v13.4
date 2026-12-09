"""SDLC-CORE-006 — ajuste por decisión del responsable (2026-12-08).

Una corrida de depreciación con activos en monedas distintas se rechaza, y el
error lista cada activo fuera de la moneda esperada (código/nombre y su moneda)
frente a la moneda base, para que se pueda corregir. Nada se contabiliza, y la
pantalla de Finanzas recibe el mensaje completo.
"""

from datetime import date
from types import SimpleNamespace

import pytest

from backend.application.use_cases.finance.capitalize_asset_use_case import CapitalizeAssetUseCase
from backend.application.use_cases.finance.run_depreciation_use_case import RunDepreciationUseCase
from backend.domain.finance.enums import TreasuryAccountType
from backend.domain.finance.exceptions import (
    CurrencyMismatchError,
    DepreciationCurrencyMismatchError,
)
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.shared.ids import new_uuid
from frontend.desktop.modules.finance.finance_presenter import FinancePresenter
from tests.integration.finance.conftest import fund, treasury


def _assets(conn):
    bank = treasury(conn, TreasuryAccountType.BANK).id
    fund(conn, bank, "9000.00", on=date(2026, 7, 1))
    made = {}
    for code, name in (("AF-001", "Vitrina"), ("AF-002", "Camión"), ("", "Laptop")):
        made[name] = CapitalizeAssetUseCase().execute(
            conn, name=name, acquisition_cost="1200.00", useful_life_months=12,
            capitalization_date=date(2026, 7, 1), operation_id=new_uuid(),
            paid_from_treasury_account_id=bank, asset_code=code)
    return made


def _set_currency(conn, asset, currency):
    """Un activo mal capturado en otra moneda (lo que el error debe señalar)."""
    conn.execute("UPDATE fixed_assets SET currency_code=? WHERE id=?", (currency, asset.id))
    conn.commit()


def _run(conn):
    return RunDepreciationUseCase().execute(conn, year=2026, month=7, operation_id=new_uuid())


def _base_currency(conn):
    with FinanceUnitOfWork(conn) as uow:
        return uow.settings.base_currency_code


def test_mixed_currencies_list_each_offending_asset(bootstrapped_conn):
    made = _assets(bootstrapped_conn)
    _set_currency(bootstrapped_conn, made["Camión"], "USD")
    _set_currency(bootstrapped_conn, made["Laptop"], "EUR")
    base = _base_currency(bootstrapped_conn)

    with pytest.raises(DepreciationCurrencyMismatchError) as caught:
        _run(bootstrapped_conn)

    error = caught.value
    assert isinstance(error, CurrencyMismatchError)  # quien ya la atrapaba sigue igual
    assert error.expected_currency == base
    assert error.mismatched == [("AF-002 — Camión", "USD"), ("Laptop", "EUR")]
    message = str(error)
    assert f"se esperaba {base}" in message
    assert "AF-002 — Camión (USD)" in message
    assert "Laptop (EUR)" in message
    assert "Vitrina" not in message  # el que está en la moneda base no se señala


def test_rejected_run_posts_nothing(bootstrapped_conn):
    made = _assets(bootstrapped_conn)
    _set_currency(bootstrapped_conn, made["Camión"], "USD")
    with pytest.raises(DepreciationCurrencyMismatchError):
        _run(bootstrapped_conn)
    assert bootstrapped_conn.execute("SELECT COUNT(*) FROM depreciation_runs").fetchone()[0] == 0
    with FinanceUnitOfWork(bootstrapped_conn) as uow:
        for asset in made.values():
            assert uow.fixed_assets.get(asset.id).accumulated_depreciation.is_zero()


def test_after_correcting_the_currency_the_run_goes_through(bootstrapped_conn):
    made = _assets(bootstrapped_conn)
    _set_currency(bootstrapped_conn, made["Camión"], "USD")
    with pytest.raises(DepreciationCurrencyMismatchError):
        _run(bootstrapped_conn)
    _set_currency(bootstrapped_conn, made["Camión"], _base_currency(bootstrapped_conn))
    assert len(_run(bootstrapped_conn)) == 3


def test_the_finance_screen_receives_the_whole_message(bootstrapped_conn):
    made = _assets(bootstrapped_conn)
    _set_currency(bootstrapped_conn, made["Camión"], "USD")
    _set_currency(bootstrapped_conn, made["Laptop"], "EUR")
    with pytest.raises(DepreciationCurrencyMismatchError) as caught:
        _run(bootstrapped_conn)
    expected = str(caught.value)

    commands = SimpleNamespace(
        run_depreciation=lambda year, month: RunDepreciationUseCase().execute(
            bootstrapped_conn, year=year, month=month, operation_id=new_uuid()))
    ok, message = FinancePresenter(query_services={}, commands=commands).run_depreciation(2026, 7)
    assert ok is False
    assert message == expected
