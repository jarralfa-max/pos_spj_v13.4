"""SDLC-ARQ-IDEM-003 — guardar una venta no borra ni reinserta lo ya confirmado;
devoluciones y ledger de caja son sólo-agregar; `payment_records` refleja el
reverso y es único por venta.

MEDIDO ANTES DEL CAMBIO (base a6ae261a): `SaleRepository.save` hacía DELETE +
INSERT de líneas, pagos, cupones, devoluciones y facturas en cada guardado; no
había disparadores sobre `sale_returns` ni `cash_ledger_entries`; el reverso no
tocaba `payment_records` (seguía CONFIRMED) y nada impedía dos por venta.
Siempre sobre bases SQLite en memoria o en el directorio temporal de pytest.
"""
from __future__ import annotations

import importlib
import sqlite3
from decimal import Decimal

import pytest

from backend.application.sales.authorization import (
    AllowAllSalesPermissionCheckerForTests,
    SalesAuthorizationPolicy,
)
from backend.application.sales.use_cases.cart_use_cases import AddSaleLineUseCase, StartSaleUseCase
from backend.application.sales.use_cases.checkout_use_cases import CheckoutSaleUseCase
from backend.application.sales.use_cases.lifecycle_use_cases import BeginSaleCheckoutUseCase
from backend.application.sales.use_cases.payment_use_cases import RecordSalePaymentUseCase
from backend.application.sales.use_cases.return_use_cases import (
    ReturnSaleLineUseCase,
    ReverseSaleUseCase,
)
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
from backend.infrastructure.db.schema.sales_schema import create_sales_schema
from backend.shared.ids import new_uuid
from tests.integration._pos_ready import open_cash_shift

m401 = importlib.import_module("migrations.standalone.401_sales_cash_append_only")


def _auth():
    return SalesAuthorizationPolicy(AllowAllSalesPermissionCheckerForTests())


class _Conn(sqlite3.Connection):
    """Conexión que además recuerda la sucursal y el cajero del turno abierto."""


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:", factory=_Conn)
    c.row_factory = sqlite3.Row
    create_sales_schema(c)
    create_inventory_schema(c)
    branch, cashier = new_uuid(), new_uuid()
    open_cash_shift(c, branch_id=branch, cashier_user_id=cashier)
    m401.run(c)
    c.commit()
    c.branch, c.cashier = branch, cashier
    yield c
    c.close()


def _sale(conn, *, method="CASH", quantity="3", checkout=True):
    sale_id = StartSaleUseCase(_auth()).execute(
        conn, branch_id=conn.branch, cashier_user_id=conn.cashier, operation_id=new_uuid(),
        actor_user_id=conn.cashier).entity_id
    AddSaleLineUseCase(_auth()).execute(
        conn, sale_id=sale_id, product_id=new_uuid(), quantity=Decimal(quantity),
        unit_price=Decimal("10.00"), actor_user_id=conn.cashier, operation_id=new_uuid())
    BeginSaleCheckoutUseCase(_auth()).execute(
        conn, sale_id=sale_id, actor_user_id=conn.cashier, operation_id=new_uuid())
    total = SaleRepository(conn).get(sale_id).totals.total
    reference = None if method == "CASH" else "AUT-" + new_uuid().replace("-", "")[-10:]
    assert RecordSalePaymentUseCase(_auth()).execute(
        conn, sale_id=sale_id, method=method, amount=total, actor_user_id=conn.cashier,
        operation_id=new_uuid(), reference=reference).success
    if checkout:
        result = CheckoutSaleUseCase(_auth(), settle_inventory=False).execute(
            conn, sale_id=sale_id, actor_user_id=conn.cashier, operation_id=new_uuid())
        assert result.success, result.message
    return sale_id


def _watch_deletes(conn):
    conn.execute("CREATE TEMP TABLE deleted_rows (tbl TEXT, row_id TEXT)")
    for table in ("sale_lines", "sale_payments", "sale_returns", "sale_coupons",
                  "sale_invoice_requests"):
        conn.execute(f"CREATE TEMP TRIGGER watch_{table} AFTER DELETE ON main.{table}"
                     f" BEGIN INSERT INTO deleted_rows VALUES ('{table}', OLD.id); END")


# ── guardar por diferencia ──────────────────────────────────────────────────
def test_saving_a_sale_again_never_deletes_its_children(conn):
    sale_id = _sale(conn)
    line_id = SaleRepository(conn).get(sale_id).lines[0].id
    assert ReturnSaleLineUseCase(_auth()).execute(
        conn, sale_id=sale_id, line_id=line_id, quantity=Decimal("1"), reason="motivo",
        actor_user_id=conn.cashier, authorizer_user_id=new_uuid(),
        operation_id=new_uuid()).success
    _watch_deletes(conn)

    repo = SaleRepository(conn)
    repo.save(repo.get(sale_id))
    assert ReturnSaleLineUseCase(_auth()).execute(
        conn, sale_id=sale_id, line_id=line_id, quantity=Decimal("1"), reason="otra",
        actor_user_id=conn.cashier, authorizer_user_id=new_uuid(),
        operation_id=new_uuid()).success

    assert conn.execute("SELECT * FROM deleted_rows").fetchall() == []
    sale = repo.get(sale_id)
    assert len(sale.lines) == 1 and len(sale.payments) == 1 and len(sale.returns) == 2


def test_a_line_removed_from_the_cart_still_leaves_it(conn):
    sale_id = StartSaleUseCase(_auth()).execute(
        conn, branch_id=conn.branch, cashier_user_id=conn.cashier, operation_id=new_uuid(),
        actor_user_id=conn.cashier).entity_id
    for _ in range(2):
        AddSaleLineUseCase(_auth()).execute(
            conn, sale_id=sale_id, product_id=new_uuid(), quantity=Decimal("1"),
            unit_price=Decimal("5"), actor_user_id=conn.cashier, operation_id=new_uuid())
    repo = SaleRepository(conn)
    sale = repo.get(sale_id)
    sale.remove_line(sale.lines[0].id)
    repo.save(sale)
    assert len(repo.get(sale_id).lines) == 1


# ── sólo-agregar ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("statement", [
    "UPDATE sale_returns SET amount='0.01'",
    "DELETE FROM sale_returns",
    "UPDATE cash_ledger_entries SET amount='0.01'",
    "DELETE FROM cash_ledger_entries",
])
def test_returns_and_cash_ledger_are_append_only(conn, statement):
    sale_id = _sale(conn)
    line_id = SaleRepository(conn).get(sale_id).lines[0].id
    assert ReturnSaleLineUseCase(_auth()).execute(
        conn, sale_id=sale_id, line_id=line_id, quantity=Decimal("1"), reason="motivo",
        actor_user_id=conn.cashier, authorizer_user_id=new_uuid(),
        operation_id=new_uuid()).success
    conn.commit()
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute(statement)


# ── payment_records ─────────────────────────────────────────────────────────
def _record_status(conn, sale_id):
    return [r["status"] for r in conn.execute(
        "SELECT status FROM payment_records WHERE sale_id=?", (sale_id,))]


@pytest.mark.parametrize("method", ["CASH", "CARD"])
def test_reversing_the_sale_reverses_its_payment_record(conn, method):
    sale_id = _sale(conn, method=method)
    assert _record_status(conn, sale_id) == ["CONFIRMED"]

    result = ReverseSaleUseCase(_auth()).execute(
        conn, sale_id=sale_id, reason="venta duplicada", actor_user_id=conn.cashier,
        authorizer_user_id=new_uuid(), operation_id=new_uuid())

    assert result.success, result.message
    assert _record_status(conn, sale_id) == ["REVERSED"]


def _cut(conn, shift_id):
    """El desglose y el efectivo esperado del Corte X del turno (misma función
    que usa el Corte Z)."""
    from backend.application.cash_register.x_cut_use_cases import _payment_snapshot, _snapshot
    from backend.infrastructure.db.repositories.cash_register.unit_of_work import (
        CashRegisterUnitOfWork,
    )
    with CashRegisterUnitOfWork(conn) as uow:
        payments = _payment_snapshot(uow, shift_id)
        expected, _ = _snapshot(uow.ledger.list_for_shift(shift_id))
    return payments, expected


def test_the_cut_leaves_out_electronic_payments_of_a_reversed_sale(conn):
    """Decisión del responsable 2026-11-16: el corte deja fuera los cobros
    electrónicos de una venta reversada. El efectivo sigue saliendo del ledger
    (venta + reverso), así que el esperado y el asiento del cierre no cambian."""
    card_sale = _sale(conn, method="CARD")
    cash_sale = _sale(conn, method="CASH")
    shift_id = conn.execute("SELECT shift_id FROM payment_records WHERE sale_id=?",
                            (card_sale,)).fetchone()[0]
    before, expected_before = _cut(conn, shift_id)
    assert before["payment.CARD.gross"] == "30.00" and before["payment.sales"] == "2"

    assert ReverseSaleUseCase(_auth()).execute(
        conn, sale_id=card_sale, reason="venta duplicada", actor_user_id=conn.cashier,
        authorizer_user_id=new_uuid(), operation_id=new_uuid()).success

    after, expected_after = _cut(conn, shift_id)
    assert "payment.CARD.gross" not in after
    assert after["payment.sales"] == "1"
    assert after["payment.CASH.gross"] == before["payment.CASH.gross"]
    assert expected_after == expected_before
    assert cash_sale


def test_the_cash_part_of_a_reversed_sale_stays_in_the_cut(conn):
    """El efectivo de la venta reversada sigue en el desglose: su reverso está en
    el ledger y el corte lo resta de ahí (no se cuenta dos veces)."""
    sale_id = _sale(conn, method="CASH")
    shift_id = conn.execute("SELECT shift_id FROM payment_records WHERE sale_id=?",
                            (sale_id,)).fetchone()[0]
    before, _ = _cut(conn, shift_id)
    ReverseSaleUseCase(_auth()).execute(
        conn, sale_id=sale_id, reason="venta duplicada", actor_user_id=conn.cashier,
        authorizer_user_id=new_uuid(), operation_id=new_uuid())
    after, expected_after = _cut(conn, shift_id)
    assert after["payment.CASH.gross"] == before["payment.CASH.gross"]
    assert expected_after == Decimal("0")


def test_a_sale_has_one_payment_record(conn):
    sale_id = _sale(conn)
    row = dict(conn.execute("SELECT * FROM payment_records WHERE sale_id=?",
                            (sale_id,)).fetchone())
    row.update(id=new_uuid(), operation_id=new_uuid())
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(f"INSERT INTO payment_records ({','.join(row)})"
                     f" VALUES ({','.join('?' for _ in row)})", tuple(row.values()))


# ── migración sobre una base con duplicados históricos ──────────────────────
def test_the_migration_keeps_historic_duplicates_and_protects_new_ones(tmp_path):
    db = sqlite3.connect(tmp_path / "pre_401.sqlite")
    db.row_factory = sqlite3.Row
    create_sales_schema(db)
    branch, cashier = new_uuid(), new_uuid()
    shift = open_cash_shift(db, branch_id=branch, cashier_user_id=cashier)
    sale_id = new_uuid()
    for when in ("2026-10-01T00:00:00", "2026-10-02T00:00:00"):
        db.execute("INSERT INTO payment_records (id,sale_id,shift_id,branch_id,amount_to_settle,"
                   "operation_id,recorded_by,recorded_at,status)"
                   " VALUES (?,?,?,?,'10',?,?,?,'CONFIRMED')",
                   (new_uuid(), sale_id, shift, branch, new_uuid(), cashier, when))
    db.commit()

    m401.run(db)
    m401.run(db)                                         # idempotente

    assert db.execute("SELECT COUNT(*) FROM payment_records").fetchone()[0] == 2
    new_sale = new_uuid()
    with pytest.raises(sqlite3.IntegrityError):
        for _ in range(2):
            db.execute("INSERT INTO payment_records (id,sale_id,shift_id,branch_id,"
                       "amount_to_settle,operation_id,recorded_by,recorded_at,status)"
                       " VALUES (?,?,?,?,'10',?,?,'2026-11-16T00:00:00','CONFIRMED')",
                       (new_uuid(), new_sale, shift, branch, new_uuid(), cashier))
    db.close()
