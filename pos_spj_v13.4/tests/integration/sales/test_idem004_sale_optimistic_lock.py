"""SDLC-ARQ-IDEM-004 — dos sesiones que editan la misma venta ya no se pisan.

MEDIDO ANTES DEL CAMBIO (base a6ae261a): `SaleRepository.save` hacía upsert sin
comparar `sales.version`; la segunda sesión borraba en silencio la línea que la
primera había agregado. Dos conexiones a una base en el directorio temporal de
pytest, nunca un `.db` real.
"""
from __future__ import annotations

import sqlite3
from decimal import Decimal

import pytest

from backend.application.sales.authorization import (
    AllowAllSalesPermissionCheckerForTests,
    SalesAuthorizationPolicy,
)
from backend.application.sales.use_cases.cart_use_cases import AddSaleLineUseCase, StartSaleUseCase
from backend.domain.sales.exceptions import SaleConcurrentModificationError
from backend.domain.sales.value_objects.quantity import Quantity
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from backend.infrastructure.db.schema.sales_schema import create_sales_schema
from backend.shared.ids import new_uuid


def _auth():
    return SalesAuthorizationPolicy(AllowAllSalesPermissionCheckerForTests())


@pytest.fixture
def two_sessions(tmp_path):
    path = tmp_path / "ventas.sqlite"
    first = sqlite3.connect(path)
    first.row_factory = sqlite3.Row
    create_sales_schema(first)
    first.commit()
    second = sqlite3.connect(path)
    second.row_factory = sqlite3.Row
    cashier = new_uuid()
    sale_id = StartSaleUseCase(_auth()).execute(
        first, branch_id=new_uuid(), cashier_user_id=cashier, operation_id=new_uuid(),
        actor_user_id=cashier).entity_id
    yield first, second, sale_id
    first.close()
    second.close()


def _add(sale, price="10"):
    sale.add_line(product_id=new_uuid(), quantity=Quantity(Decimal("1")),
                  unit_price=Decimal(price))


def test_the_second_save_of_a_stale_copy_is_a_conflict(two_sessions):
    first, second, sale_id = two_sessions
    repo_a, repo_b = SaleRepository(first), SaleRepository(second)
    copy_a, copy_b = repo_a.get(sale_id), repo_b.get(sale_id)

    _add(copy_b, "20")
    repo_b.save(copy_b)
    second.commit()

    _add(copy_a, "10")
    with pytest.raises(SaleConcurrentModificationError):
        repo_a.save(copy_a)
    first.rollback()

    lines = SaleRepository(first).get(sale_id).lines
    assert [line.unit_price for line in lines] == [Decimal("20")]


def test_saving_twice_in_the_same_session_is_not_a_conflict(two_sessions):
    first, _second, sale_id = two_sessions
    repo = SaleRepository(first)
    sale = repo.get(sale_id)
    _add(sale)
    repo.save(sale)
    _add(sale)
    repo.save(sale)
    first.commit()
    assert len(SaleRepository(first).get(sale_id).lines) == 2


def test_a_use_case_turns_the_conflict_into_an_explicit_result(two_sessions, monkeypatch):
    """Dentro de una UoW SQLite ya serializa; el conflicto llega por el
    repositorio (otra conexión fuera de transacción, el central). El caso de
    uso no revienta: responde CONCURRENT_MODIFICATION y no guarda nada."""
    first, _second, sale_id = two_sessions

    def _stale(self, sale):
        raise SaleConcurrentModificationError("La venta cambió en otra sesión")

    monkeypatch.setattr(SaleRepository, "save", _stale)
    cashier = SaleRepository(first).get(sale_id).cashier_user_id
    result = AddSaleLineUseCase(_auth()).execute(
        first, sale_id=sale_id, product_id=new_uuid(), quantity=Decimal("1"),
        unit_price=Decimal("10"), actor_user_id=cashier, operation_id=new_uuid())

    assert not result.success and result.error_code == "CONCURRENT_MODIFICATION"
    monkeypatch.undo()
    assert SaleRepository(first).get(sale_id).lines == []
