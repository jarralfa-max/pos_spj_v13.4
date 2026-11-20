"""SDLC-LOY-001, decisión del responsable 2026-11-19 («sí»): un cupón de valor fijo
crea pasivo al emitirse, el canje se aplica contra ese pasivo y lo que caduca
(o lo que el canje no usó) pasa a ingreso por breakage. Cuentas: las del perfil
contable PROMOTIONAL_COUPON que ya siembra Finanzas (4203 contra-ingreso por
cupones, 2134 saldos promocionales, 7110 breakage, 4201 descuento de la venta).
Un cupón de porcentaje no tiene valor al emitirse: no crea pasivo."""

from __future__ import annotations

from decimal import Decimal

from backend.application.commercial_instruments.use_cases import coupon_use_cases as cu
from backend.domain.commercial_instruments.enums import CommercialBenefitType, CouponType
from backend.shared.ids import new_uuid
from tests.integration.loyalty.test_loyalty_finance_posting import (  # noqa: F401 - fixtures
    AUTH,
    BRANCH,
    USER,
    _balance,
    _entries_balance,
    _ok,
    _run,
    conn,
    template_db,
)

_LIABILITY, _CONTRA, _BREAKAGE, _DISCOUNT = "2134", "4203", "7110", "4201"


def _coupon(conn, value="25", benefit=CommercialBenefitType.FIXED_AMOUNT,
            coupon_type="PERSONALIZED", valid_to=None) -> tuple[str, str]:
    definicion = _ok(cu.CreateCouponDefinitionUseCase(AUTH).execute(
        conn, code=f"CD-{new_uuid()[-6:]}", name="Cupón", coupon_type=CouponType(coupon_type),
        benefit_type=benefit, benefit_value=Decimal(value), actor_user_id=USER,
        operation_id=new_uuid(), valid_to=valid_to))
    cupon = _ok(cu.IssueCouponInstanceUseCase(AUTH).execute(
        conn, definition_id=definicion.entity_id, code=f"CUP-{new_uuid()[-6:]}",
        actor_user_id=USER, actor_branch_id=BRANCH, operation_id=new_uuid()))
    code = conn.execute("SELECT code FROM coupon_instances WHERE id=?",
                        (cupon.entity_id,)).fetchone()[0]
    return cupon.entity_id, code


def _redeem(conn, instance_id, code, applied):
    _ok(cu.ValidateAndReserveCouponUseCase(AUTH).execute(
        conn, code=code, sale_id=new_uuid(), actor_user_id=USER, actor_branch_id=BRANCH,
        operation_id=new_uuid()))
    _ok(cu.ConfirmCouponRedemptionUseCase(AUTH).execute(
        conn, coupon_instance_id=instance_id, amount_applied=Decimal(applied),
        redeemed_by_user_id=USER, actor_branch_id=BRANCH, operation_id=new_uuid()))


def test_issuing_a_fixed_amount_coupon_recognizes_a_liability(conn):
    _coupon(conn, "25")
    summary = _run(conn)
    assert summary.failed == 0, summary.warnings
    assert _balance(conn, _LIABILITY) == Decimal("-25.00")
    assert _balance(conn, _CONTRA) == Decimal("25.00")
    _entries_balance(conn)


def test_percentage_coupon_creates_no_liability(conn):
    _coupon(conn, "10", benefit=CommercialBenefitType.PERCENTAGE)
    _run(conn)
    assert _balance(conn, _LIABILITY) == Decimal("0")


def test_redemption_is_applied_against_the_liability(conn):
    instance, code = _coupon(conn, "25")
    _run(conn)
    _redeem(conn, instance, code, "25")
    assert _run(conn).failed == 0
    assert _balance(conn, _LIABILITY) == Decimal("0")
    assert _balance(conn, _DISCOUNT) == Decimal("-25.00")
    assert _balance(conn, _CONTRA) == Decimal("25.00")
    _entries_balance(conn)


def test_unused_part_of_a_redemption_goes_to_breakage(conn):
    instance, code = _coupon(conn, "25")
    _redeem(conn, instance, code, "18")  # venta menor que el cupón
    assert _run(conn).failed == 0
    assert _balance(conn, _LIABILITY) == Decimal("0")
    assert _balance(conn, _DISCOUNT) == Decimal("-18.00")
    assert _balance(conn, _BREAKAGE) == Decimal("-7.00")
    _entries_balance(conn)


def test_expired_coupon_releases_the_liability_into_breakage(conn):
    _coupon(conn, "25", valid_to="2020-01-01")
    _run(conn)
    _ok(cu.ExpireCouponsUseCase(AUTH).execute(
        conn, now_iso="2021-01-01T12:00:00+00:00", operation_id_prefix=new_uuid()))
    assert _run(conn).failed == 0
    assert _balance(conn, _LIABILITY) == Decimal("0")
    assert _balance(conn, _BREAKAGE) == Decimal("-25.00")
    _entries_balance(conn)
    # Idempotente.
    _run(conn)
    assert _balance(conn, _BREAKAGE) == Decimal("-25.00")


def test_cancelled_coupon_withdraws_the_recognition(conn):
    instance, _ = _coupon(conn, "25")
    _run(conn)
    _ok(cu.CancelCouponInstanceUseCase(AUTH).execute(
        conn, coupon_instance_id=instance, reason="emitido por error", actor_user_id=USER,
        actor_branch_id=BRANCH, operation_id=new_uuid()))
    assert _run(conn).failed == 0
    assert _balance(conn, _LIABILITY) == Decimal("0")
    assert _balance(conn, _CONTRA) == Decimal("0")
    assert _balance(conn, _BREAKAGE) == Decimal("0")


def test_supplier_funded_coupon_keeps_its_receivable_and_no_liability(conn):
    instance, code = _coupon(conn, "25", coupon_type="SUPPLIER_FUNDED")
    _redeem(conn, instance, code, "25")
    _run(conn)
    assert _balance(conn, _LIABILITY) == Decimal("0")
    assert _balance(conn, "1135") == Decimal("25.00")


def test_a_coupon_can_only_be_redeemed_inside_a_sale(conn):
    """Decisión del responsable 2026-11-20: «siempre se hace el canje dentro de
    una venta». Un cupón apartado sin venta (dato legado o escrito a mano) no se
    canjea, y el canje dentro de una venta sigue aplicándose contra 2134."""
    instance, _ = _coupon(conn, "25")
    conn.execute("UPDATE coupon_instances SET status='RESERVED', sale_id=NULL WHERE id=?",
                 (instance,))
    conn.commit()
    result = cu.ConfirmCouponRedemptionUseCase(AUTH).execute(
        conn, coupon_instance_id=instance, amount_applied=Decimal("25"),
        redeemed_by_user_id=USER, actor_branch_id=BRANCH, operation_id=new_uuid())
    assert not result.success
    assert "venta" in result.message
    assert conn.execute("SELECT COUNT(*) FROM coupon_redemptions").fetchone()[0] == 0

    inside, code = _coupon(conn, "25")
    _redeem(conn, inside, code, "25")
    assert _run(conn).failed == 0
    # Sólo queda el pasivo del cupón que no se pudo canjear.
    assert _balance(conn, _LIABILITY) == Decimal("-25.00")
    assert _balance(conn, _DISCOUNT) == Decimal("-25.00")
    _entries_balance(conn)
