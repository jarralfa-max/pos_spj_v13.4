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
    """Como el POS: `valid_to` sin hora vale todo ese día LOCAL del negocio."""
    from datetime import datetime, timedelta

    from backend.bootstrap.wiring.event_wiring import loyalty_sales_tick
    from backend.shared.business_dates import resolve_timezone

    today = datetime.now(resolve_timezone(None)).date()
    last_day = _coupon(conn, "HOY10", today.isoformat())
    yesterday = _coupon(conn, "AYER10", (today - timedelta(days=1)).isoformat())

    loyalty_sales_tick(conn, None)

    assert _status(conn, last_day) == "ACTIVE"
    assert _status(conn, yesterday) == "EXPIRED"


# ── Decisión del responsable 2026-11-19: hora LOCAL en el POS y en el barrido ──
_DAY = "2025-03-10"
#: 19:00 en Ciudad de México (UTC-6, sin horario de verano desde 2022) = 01:00 UTC
#: del día siguiente. Fecha pasada: el resultado no depende del reloj del equipo.
_SEVEN_PM_LOCAL = "2025-03-11T01:00:00+00:00"


def test_sweep_keeps_a_coupon_valid_until_today_at_7pm_local(conn):
    from backend.application.commercial_instruments.use_cases.coupon_use_cases import (
        ExpireCouponsUseCase,
    )

    today = _coupon(conn, "HASTAHOY", _DAY)
    yesterday = _coupon(conn, "HASTAAYER", "2025-03-09")
    result = ExpireCouponsUseCase().execute(conn, now_iso=_SEVEN_PM_LOCAL,
                                            operation_id_prefix=new_uuid())
    assert result.success
    assert _status(conn, today) == "ACTIVE"
    assert _status(conn, yesterday) == "EXPIRED"


def test_pos_accepts_a_coupon_valid_until_today_at_7pm_local(conn):
    from backend.application.loyalty.queries.customer_benefits_query import (
        CustomerBenefitsRequest,
        EvaluateCustomerBenefitsQuery,
    )

    _coupon(conn, "POSHOY", _DAY)
    _coupon(conn, "POSAYER", "2025-03-09")
    evaluation = EvaluateCustomerBenefitsQuery(conn).execute(CustomerBenefitsRequest(
        customer_id=None, branch_id=None, subtotal=Decimal("100"),
        coupon_codes=("POSHOY-1", "POSAYER-1"), occurred_at=_SEVEN_PM_LOCAL))
    rejected = {b["reference"]: b["reason"] for b in evaluation.ineligible_benefits}
    assert "POSHOY-1" not in rejected, rejected
    assert rejected.get("POSAYER-1") == "El cupón ya venció"


def test_validity_rule_is_local_and_shared():
    from datetime import datetime, timezone

    from backend.domain.commercial_instruments.policies.coupon_validity_policy import (
        EXPIRED,
        VALID,
        coupon_validity,
    )
    from backend.shared.business_dates import resolve_timezone

    local = datetime.fromisoformat(_SEVEN_PM_LOCAL).astimezone(resolve_timezone(None))
    assert local.hour == 19
    assert coupon_validity(None, _DAY, local) == VALID
    assert coupon_validity(None, "2025-03-09", local) == EXPIRED
    # Con hora y zona manda el instante, sea cual sea la zona del negocio.
    assert coupon_validity(None, "2025-03-11T00:30:00+00:00", local) == EXPIRED
    assert coupon_validity(None, "2025-03-10T20:00:00", local) == VALID  # sin zona = local
    assert coupon_validity(None, None, datetime.now(timezone.utc)) == VALID
