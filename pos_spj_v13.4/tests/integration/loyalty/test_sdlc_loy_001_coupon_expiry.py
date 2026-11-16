"""SDLC-LOY-001 — los cupones vencidos caducan en el ciclo periódico del shell
(``loyalty_sales_tick``), no sólo en pruebas."""

from __future__ import annotations

import sqlite3
from decimal import Decimal

import pytest

from backend.application.commercial_instruments.use_cases.coupon_use_cases import (
    CreateCouponDefinitionUseCase,
    IssueCouponInstanceUseCase,
)
from backend.application.loyalty.authorization import LoyaltyAuthorizationPolicy
from backend.domain.commercial_instruments.enums import CommercialBenefitType, CouponType
from backend.shared.ids import new_uuid


@pytest.fixture(scope="module")
def template():
    from migrations import engine

    conn = sqlite3.connect(":memory:")
    engine.up(conn)
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def conn(template):
    copy = sqlite3.connect(":memory:")
    template.backup(copy)
    yield copy
    copy.close()


def _coupon(conn, code: str, valid_to: str | None) -> str:
    auth = LoyaltyAuthorizationPolicy.permissive_for_tests()
    definition = CreateCouponDefinitionUseCase(auth).execute(
        conn, code=code, name=code, coupon_type=CouponType.PUBLIC_CODE,
        benefit_type=CommercialBenefitType.PERCENTAGE, benefit_value=Decimal("10"),
        actor_user_id=new_uuid(), operation_id=new_uuid(), valid_to=valid_to)
    assert definition.success, definition.message
    issued = IssueCouponInstanceUseCase(auth).execute(
        conn, definition_id=definition.entity_id, code=f"{code}-1", actor_user_id=new_uuid(),
        actor_branch_id=new_uuid(), operation_id=new_uuid())
    assert issued.success, issued.message
    return issued.entity_id


def _status(conn, instance_id: str) -> str:
    return conn.execute("SELECT status FROM coupon_instances WHERE id=?",
                        (instance_id,)).fetchone()[0]


def test_the_periodic_tick_expires_past_due_coupons(conn):
    from backend.bootstrap.wiring.event_wiring import loyalty_sales_tick

    old = _coupon(conn, "VIEJO10", "2020-01-01T00:00:00+00:00")
    current = _coupon(conn, "VIGENTE10", "2999-01-01T00:00:00+00:00")
    open_ended = _coupon(conn, "SINFIN10", None)

    result = loyalty_sales_tick(conn, None)

    assert _status(conn, old) == "EXPIRED"
    assert _status(conn, current) == "ACTIVE"
    assert _status(conn, open_ended) == "ACTIVE"
    assert result.get("coupons_expired") == 1
    # Idempotente: la segunda pasada no vuelve a caducar nada.
    assert loyalty_sales_tick(conn, None).get("coupons_expired") == 0


def test_a_date_only_coupon_is_valid_through_its_last_day(conn):
    """Como el POS: `valid_to` sin hora vale todo ese día (UTC)."""
    from datetime import datetime, timedelta, timezone

    from backend.bootstrap.wiring.event_wiring import loyalty_sales_tick

    today = datetime.now(timezone.utc).date()
    last_day = _coupon(conn, "HOY10", today.isoformat())
    yesterday = _coupon(conn, "AYER10", (today - timedelta(days=1)).isoformat())

    loyalty_sales_tick(conn, None)

    assert _status(conn, last_day) == "ACTIVE"
    assert _status(conn, yesterday) == "EXPIRED"
