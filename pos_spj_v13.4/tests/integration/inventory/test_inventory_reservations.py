"""INV-10 — reservations + allocations: availability, lifecycle, idempotency, FEFO."""

from datetime import date, timedelta
from decimal import Decimal

import sqlite3

import pytest

from backend.application.inventory.authorization import InventoryAuthorizationPolicy
from backend.application.inventory.queries.reservation_query_service import (
    ReservationQueryService,
)
from backend.application.inventory.use_cases import (
    AllocateReservationUseCase,
    CreateReservationUseCase,
    PostInventoryMovementUseCase,
    RegisterInventoryLotUseCase,
    ReleaseReservationUseCase,
    SetLotQualityStatusUseCase,
)
from backend.domain.inventory.entities.inventory_movement import (
    InventoryMovement,
    InventoryMovementLine,
)
from backend.domain.inventory.enums import (
    InventoryStatus,
    LotOrigin,
    LotQualityStatus,
    MovementType,
    ReservationSource,
    ReservationStatus,
)
from backend.infrastructure.db.repositories.inventory.unit_of_work import (
    InventoryUnitOfWork,
)
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_inventory_schema(c)
    c.commit()
    yield c
    c.close()


def _receipt(conn, qty="10", loc="loc1", lot=None, op="r1", product="p1", wh="w1"):
    line = InventoryMovementLine.create(product_id=product, quantity=Decimal(qty),
                                        to_location_id=loc, lot_id=lot)
    mv = InventoryMovement.create(
        movement_type=MovementType.PURCHASE_RECEIPT, branch_id="b1", warehouse_id=wh,
        source_module="procurement", source_document_type="GR", source_document_id="gr1",
        operation_id=op, created_by_user_id="u1", lines=[line])
    PostInventoryMovementUseCase().execute(conn, mv, actor_user_id="u1")


def _available(conn, product="p1", loc="loc1", lot=None):
    with InventoryUnitOfWork(conn) as uow:
        bal = uow.balances.get(product_id=product, branch_id="b1", warehouse_id="w1",
                               inventory_status=InventoryStatus.AVAILABLE,
                               location_id=loc, lot_id=lot)
        return bal.available_quantity if bal else Decimal("0")


def _reserve(conn, qty="4", op="op-1", loc="loc1", lot=None):
    return CreateReservationUseCase().execute(
        conn, product_id="p1", branch_id="b1", warehouse_id="w1",
        source=ReservationSource.SALE, source_document_id="s1", quantity=Decimal(qty),
        operation_id=op, actor_user_id="u1", location_id=loc, lot_id=lot)


class TestCreateReservation:
    def test_reduces_availability_without_moving_stock(self, conn):
        _receipt(conn, "10")
        assert _available(conn) == Decimal("10")
        res = _reserve(conn, "4")
        assert res.success and _available(conn) == Decimal("6")
        with InventoryUnitOfWork(conn) as uow:
            bal = uow.balances.get(product_id="p1", branch_id="b1", warehouse_id="w1",
                                   inventory_status=InventoryStatus.AVAILABLE,
                                   location_id="loc1")
            assert bal.quantity == Decimal("10")  # on-hand unchanged
            assert bal.reserved_quantity == Decimal("4")

    def test_over_availability_fails(self, conn):
        _receipt(conn, "3")
        res = _reserve(conn, "5")
        assert not res.success and res.error_code == "INVENTORY_RULE_VIOLATION"
        assert _available(conn) == Decimal("3")

    def test_no_balance_fails(self, conn):
        res = _reserve(conn, "1")
        assert not res.success and res.error_code == "INSUFFICIENT_AVAILABILITY"

    def test_idempotent(self, conn):
        _receipt(conn, "10")
        _reserve(conn, "4", op="op-1")
        res2 = _reserve(conn, "4", op="op-1")
        assert res2.data.get("already_processed") and _available(conn) == Decimal("6")

    def test_emits_reserved_event(self, conn):
        _receipt(conn, "10")
        _reserve(conn, "4")
        with InventoryUnitOfWork(conn) as uow:
            assert any(p["event_name"] == "INVENTORY_RESERVED"
                       for p in uow.outbox.list_pending())

    def test_permission_denied(self, conn):
        _receipt(conn, "10")
        class Deny:
            def has_permission(self, u, p):
                return False
        res = CreateReservationUseCase(InventoryAuthorizationPolicy(Deny())).execute(
            conn, product_id="p1", branch_id="b1", warehouse_id="w1",
            source=ReservationSource.SALE, source_document_id="s1", quantity=Decimal("1"),
            operation_id="op-1", actor_user_id="u1", location_id="loc1")
        assert not res.success and res.error_code == "PERMISSION_DENIED"


class TestReleaseReservation:
    def test_release_restores_availability(self, conn):
        _receipt(conn, "10")
        r = _reserve(conn, "4")
        assert _available(conn) == Decimal("6")
        rel = ReleaseReservationUseCase().execute(
            conn, reservation_id=r.entity_id, operation_id="rel-1", actor_user_id="u1",
            reason="cancelada")
        assert rel.success and _available(conn) == Decimal("10")
        with InventoryUnitOfWork(conn) as uow:
            assert uow.reservations.get(r.entity_id).status is ReservationStatus.RELEASED

    def test_release_idempotent(self, conn):
        _receipt(conn, "10")
        r = _reserve(conn, "4")
        ReleaseReservationUseCase().execute(conn, reservation_id=r.entity_id,
                                            operation_id="rel-1", actor_user_id="u1")
        res2 = ReleaseReservationUseCase().execute(conn, reservation_id=r.entity_id,
                                                   operation_id="rel-2", actor_user_id="u1")
        assert res2.data.get("already_processed") and _available(conn) == Decimal("10")

    def test_release_missing(self, conn):
        res = ReleaseReservationUseCase().execute(
            conn, reservation_id="nope", operation_id="rel-1", actor_user_id="u1")
        assert not res.success and res.error_code == "RESERVATION_NOT_FOUND"


class TestAllocateReservation:
    def test_allocates_lots_fefo(self, conn):
        # Aggregate availability at a lot-less location backs the reservation;
        # lot-specific balances feed the FEFO allocation (earliest expiry first).
        # Fechas relativas a hoy para que FEFO sea determinista sin depender del
        # calendario: SOON caduca antes que LATE y ninguno está vencido.
        soon_exp = (date.today() + timedelta(days=10)).isoformat()
        late_exp = (date.today() + timedelta(days=60)).isoformat()
        RegisterInventoryLotUseCase().execute(conn, product_id="p1", lot_code="SOON",
            origin_type=LotOrigin.PURCHASE, operation_id="l1", actor_user_id="u1",
            expiration_date=soon_exp)
        RegisterInventoryLotUseCase().execute(conn, product_id="p1", lot_code="LATE",
            origin_type=LotOrigin.PURCHASE, operation_id="l2", actor_user_id="u1",
            expiration_date=late_exp)
        with InventoryUnitOfWork(conn) as uow:
            soon = uow.lots.get_by_code("p1", "SOON").id
            late = uow.lots.get_by_code("p1", "LATE").id
        _receipt(conn, "3", loc="stage", lot=None, op="r-agg")   # backs reservation
        _receipt(conn, "5", loc="loc1", lot=soon, op="r-soon")   # allocation candidate
        _receipt(conn, "5", loc="loc2", lot=late, op="r-late")   # allocation candidate
        r = _reserve(conn, "3", loc="stage", lot=None)
        alloc = AllocateReservationUseCase().execute(
            conn, reservation_id=r.entity_id, operation_id="al-1", actor_user_id="u1")
        assert alloc.success and alloc.data["allocations"] >= 1
        with InventoryUnitOfWork(conn) as uow:
            rows = uow.reservations.list_allocations(r.entity_id)
            assert rows and rows[0]["lot_id"] == soon  # FEFO → SOON first
            assert uow.reservations.get(r.entity_id).status is ReservationStatus.ALLOCATED

    def test_allocation_stays_within_reservation_warehouse(self, conn):
        # §22/§5.3: la asignación no debe ligar un lote de OTRO almacén aunque su
        # caducidad sea más próxima (FEFO). La reserva es de w1; el lote de w2 (que
        # caduca antes) nunca debe elegirse.
        soon_exp = (date.today() + timedelta(days=10)).isoformat()
        late_exp = (date.today() + timedelta(days=60)).isoformat()
        RegisterInventoryLotUseCase().execute(conn, product_id="p1", lot_code="W1LOT",
            origin_type=LotOrigin.PURCHASE, operation_id="lw1", actor_user_id="u1",
            branch_id="b1", expiration_date=late_exp)
        RegisterInventoryLotUseCase().execute(conn, product_id="p1", lot_code="W2LOT",
            origin_type=LotOrigin.PURCHASE, operation_id="lw2", actor_user_id="u1",
            branch_id="b1", expiration_date=soon_exp)
        with InventoryUnitOfWork(conn) as uow:
            w1lot = uow.lots.get_by_code("p1", "W1LOT").id
            w2lot = uow.lots.get_by_code("p1", "W2LOT").id
        _receipt(conn, "3", loc="stage", lot=None, op="r-agg", wh="w1")  # respalda reserva
        _receipt(conn, "5", loc="loc1", lot=w1lot, op="r-w1", wh="w1")   # candidato w1
        _receipt(conn, "5", loc="loc2", lot=w2lot, op="r-w2", wh="w2")   # candidato w2 (antes)
        r = _reserve(conn, "3", loc="stage", lot=None)                    # reserva en w1
        alloc = AllocateReservationUseCase().execute(
            conn, reservation_id=r.entity_id, operation_id="al-1", actor_user_id="u1")
        assert alloc.success
        with InventoryUnitOfWork(conn) as uow:
            rows = uow.reservations.list_allocations(r.entity_id)
        assert rows and all(row["lot_id"] == w1lot for row in rows)  # nunca el de w2

    def test_blocked_lot_is_never_allocated(self, conn):
        # §22/§9.1: un lote bloqueado no es candidato de asignación aunque tenga la
        # caducidad más próxima — su stock se movió al bucket QUALITY_BLOCKED.
        soon_exp = (date.today() + timedelta(days=10)).isoformat()
        late_exp = (date.today() + timedelta(days=60)).isoformat()
        RegisterInventoryLotUseCase().execute(conn, product_id="p1", lot_code="SOON",
            origin_type=LotOrigin.PURCHASE, operation_id="l1", actor_user_id="u1",
            branch_id="b1", expiration_date=soon_exp)
        RegisterInventoryLotUseCase().execute(conn, product_id="p1", lot_code="LATE",
            origin_type=LotOrigin.PURCHASE, operation_id="l2", actor_user_id="u1",
            branch_id="b1", expiration_date=late_exp)
        with InventoryUnitOfWork(conn) as uow:
            soon = uow.lots.get_by_code("p1", "SOON").id
            late = uow.lots.get_by_code("p1", "LATE").id
        _receipt(conn, "3", loc="stage", lot=None, op="r-agg")
        _receipt(conn, "5", loc="loc1", lot=soon, op="r-soon")
        _receipt(conn, "5", loc="loc2", lot=late, op="r-late")
        SetLotQualityStatusUseCase().execute(
            conn, lot_id=soon, new_status=LotQualityStatus.BLOCKED,
            operation_id="blk-soon", actor_user_id="qa", reason="daño")
        r = _reserve(conn, "3", loc="stage", lot=None)
        alloc = AllocateReservationUseCase().execute(
            conn, reservation_id=r.entity_id, operation_id="al-1", actor_user_id="u1")
        assert alloc.success
        with InventoryUnitOfWork(conn) as uow:
            rows = uow.reservations.list_allocations(r.entity_id)
        assert rows and all(row["lot_id"] == late for row in rows)  # nunca SOON


class TestReservationQueryId:
    def test_list_active_for_product_returns_id(self, conn):
        _receipt(conn, "10")
        r = _reserve(conn, "4")
        rows = ReservationQueryService(conn).list_active_for_product(
            product_id="p1", branch_id="b1")
        assert len(rows) == 1 and rows[0]["id"] == r.entity_id


class TestReservationEventsCarryTheirOrigin:
    """SDLC-SEC-003 fase C: el central acepta un hecho de Inventario enviado por una
    caja sólo si trae la operación de origen; las reservas no la publicaban."""

    @staticmethod
    def _payloads(conn, event_name):
        import json
        return [json.loads(r[0]) for r in conn.execute(
            "SELECT payload_json FROM inventory_outbox WHERE event_name=?", (event_name,))]

    def test_reserved_and_released_carry_source_document(self, conn):
        _receipt(conn, "10")
        res = _reserve(conn, "4")
        ReleaseReservationUseCase().execute(conn, reservation_id=res.entity_id,
                                            operation_id="op-rel", actor_user_id="u1")
        for nombre in ("INVENTORY_RESERVED", "INVENTORY_RESERVATION_RELEASED"):
            (payload,) = self._payloads(conn, nombre)
            assert payload["source_document_type"] == "SALE"
            assert payload["source_document_id"] == "s1"

    def test_sale_reservation_carries_source_document_type(self, conn):
        from backend.application.inventory.use_cases.sale_reservation_use_cases import (
            ReserveStockForSaleUseCase,
        )
        _receipt(conn, "10")
        res = ReserveStockForSaleUseCase(
            InventoryAuthorizationPolicy.permissive_for_tests()).execute(
            conn, product_id="p1", branch_id="b1", warehouse_id="w1",
            quantity=Decimal("3"), source_document_id="venta-1", operation_id="op-v",
            actor_user_id="u1", lot_required=False)
        assert res.success, res.message
        (payload,) = self._payloads(conn, "INVENTORY_RESERVED")
        assert payload["source_document_type"] == "SALE"
        assert payload["source_document_id"] == "venta-1"
