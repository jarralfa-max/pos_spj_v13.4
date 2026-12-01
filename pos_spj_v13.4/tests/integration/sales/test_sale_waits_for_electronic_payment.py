"""SDLC-PAY-008 — la venta espera el pago electrónico verificado.

Antes `PAYMENT_PENDING` no lo usaba nadie: toda venta pasaba a COMPLETED en el
mismo clic, con Caja, asiento y puntos aunque el pago no se aprobara. Ahora:
aprobado → completa; rechazado/expirado → regresa a cobro sin efectos; una
aprobación tardía queda en revisión sin tocar la venta.

Por la composición real del POS (inventario, Caja, Finanzas) y un proveedor
FALSO: nunca se habla con Mercado Pago.
"""
from __future__ import annotations

import importlib
from decimal import Decimal

import pytest

from backend.application.sales.integrations.wiring import dispatch_sales_outbox
from backend.application.sales.use_cases.electronic_payment_use_cases import (
    CancelSaleElectronicPaymentUseCase,
    ResolveSaleElectronicPaymentUseCase,
    StartSaleElectronicPaymentUseCase,
)
from backend.domain.payments.enums import PaymentIntentStatus
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.infrastructure.db.schema.feature_flags_schema import create_feature_flags_schema
from backend.infrastructure.payments.fake_provider import FakePaymentProvider
from backend.shared.ids import new_uuid
from tests.integration.test_sales_checkout_settles_everything import (  # noqa: F401
    _saldo,
    bus,
    conn,
    mostrador,
)

_M460 = importlib.import_module("migrations.standalone.460_payment_intents")


@pytest.fixture
def pos(conn, mostrador, bus):
    presenter, pollo, wh, branch = mostrador
    create_feature_flags_schema(conn)
    _M460.run(conn)
    flag = conn.execute("SELECT id FROM ff_flags WHERE code='pagos.mercado_pago'").fetchone()
    conn.execute(
        "INSERT INTO ff_rules (id, flag_id, scope_type, scope_id, enabled, rollout_percentage,"
        " active, created_at, updated_at) VALUES (?,?,'BRANCH',?,1,100,1,'x','x')",
        (new_uuid(), flag[0], branch))
    conn.commit()
    provider = FakePaymentProvider()
    return presenter, pollo, wh, branch, provider


def _use_cases(presenter, provider):
    """Las mismas políticas con que la composición del POS arma el cobro."""
    from frontend.desktop.modules.sales_pos import composition as comp
    from backend.application.inventory.authorization import InventoryAuthorizationPolicy
    from backend.application.inventory.session_authorization import (
        InventorySessionPermissionChecker,
    )
    from backend.application.sales.authorization import SalesAuthorizationPolicy
    from backend.application.sales.session_authorization import SalesSessionPermissionChecker

    session = presenter._session
    auth = SalesAuthorizationPolicy(SalesSessionPermissionChecker(session))
    inv = InventoryAuthorizationPolicy(InventorySessionPermissionChecker(session))
    kw = dict(authorization=auth, inventory_authorization=inv)
    assert comp  # la composición real sigue importable
    return (StartSaleElectronicPaymentUseCase(provider, **kw),
            ResolveSaleElectronicPaymentUseCase(provider, **kw),
            CancelSaleElectronicPaymentUseCase(provider, **kw), session.user_id)


def _venta_en_cobro(presenter, pollo, cantidad="3"):
    sid = presenter.start_sale().entity_id
    assert presenter.add_line(sale_id=sid, product_id=pollo, quantity=Decimal(cantidad),
                              unit_price=Decimal("1"),
                              product_snapshot={"name": "Pollo"}).success
    assert presenter.begin_checkout(sale_id=sid).success
    return sid


def _estado(conn, sid):
    return conn.execute("SELECT status FROM sales WHERE id=?", (sid,)).fetchone()[0]


def _efectos(conn, sid):
    return {
        "completed": conn.execute(
            "SELECT COUNT(*) FROM sales_outbox WHERE event_name='SALE_COMPLETED'"
            " AND payload_json LIKE ?", (f"%{sid}%",)).fetchone()[0],
        "pagos": conn.execute("SELECT COUNT(*) FROM sale_payments WHERE sale_id=?",
                              (sid,)).fetchone()[0],
        "caja": conn.execute("SELECT COUNT(*) FROM cash_ledger_entries").fetchone()[0],
        "asientos": conn.execute("SELECT COUNT(*) FROM journal_entries"
                                 " WHERE source_document_id=?", (sid,)).fetchone()[0],
    }


_SIN_EFECTOS = {"completed": 0, "pagos": 0, "caja": 0, "asientos": 0}


def _iniciar(start, conn, sid, actor, amount="300"):
    r = start.execute(conn, sale_id=sid, amount=Decimal(amount), actor_user_id=actor,
                      operation_id=new_uuid())
    assert r.success, r.message
    return r


def test_iniciar_deja_la_venta_esperando_con_reserva_y_sin_efectos(conn, pos):
    presenter, pollo, wh, _b, provider = pos
    start, _resolve, _cancel, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo)

    r = _iniciar(start, conn, sid, actor)

    assert _estado(conn, sid) == "PAYMENT_PENDING"
    assert _efectos(conn, sid) == _SIN_EFECTOS
    assert conn.execute("SELECT COUNT(*) FROM sales_outbox WHERE event_name="
                        "'SALE_PAYMENT_PENDING'").fetchone()[0] == 1
    reservado = conn.execute("SELECT COUNT(*) FROM inventory_reservation WHERE status IN ('PENDING','CONFIRMED')"
                             ).fetchone()[0]
    assert reservado >= 1
    assert _saldo(conn, pollo, wh) == Decimal("10")   # no sale todavía
    intent = PaymentIntentRepository(conn).get(r.data["intent_id"])
    assert intent.status is PaymentIntentStatus.PENDING and intent.amount == Decimal("300")


def test_mientras_espera_no_se_cobra_otra_cosa_ni_se_completa_ni_se_cancela(conn, pos):
    presenter, pollo, _wh, _b, provider = pos
    start, *_rest, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo)
    _iniciar(start, conn, sid, actor)

    assert not presenter.record_payment(sale_id=sid, method="CASH",
                                        amount=Decimal("300")).success
    assert not presenter.checkout_sale(sale_id=sid).success
    assert not presenter.cancel_sale(sale_id=sid, reason="se fue").success
    assert _estado(conn, sid) == "PAYMENT_PENDING"
    assert _efectos(conn, sid) == _SIN_EFECTOS


def test_aprobado_completa_con_caja_asiento_e_inventario(conn, pos, bus):
    presenter, pollo, wh, _b, provider = pos
    start, resolve, _cancel, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo)
    r = _iniciar(start, conn, sid, actor)
    intent = PaymentIntentRepository(conn).get(r.data["intent_id"])

    pending = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())
    assert pending.success and pending.data.get("pending")
    provider.set_status(intent.provider_order_id, "processed", payment_id="MP-90001",
                        status_detail="accredited")
    done = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())
    dispatch_sales_outbox(conn, bus)

    assert done.success, done.message
    assert _estado(conn, sid) == "COMPLETED"
    pago = conn.execute("SELECT method, amount, reference FROM sale_payments WHERE sale_id=?",
                        (sid,)).fetchall()
    assert [(m, Decimal(a), ref) for m, a, ref in pago] == [
        ("MERCADO_PAGO", Decimal("300"), "MP-90001")]
    assert _saldo(conn, pollo, wh) == Decimal("7")
    efectos = _efectos(conn, sid)
    assert efectos["completed"] == 1 and efectos["asientos"] >= 1

    # Repetir la resolución no duplica nada.
    again = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())
    assert again.success
    assert _efectos(conn, sid) == efectos


@pytest.mark.parametrize("externo, codigo", [("failed", "REJECTED"), ("expired", "EXPIRED")])
def test_rechazado_o_expirado_regresa_a_cobro_sin_efectos(conn, pos, externo, codigo):
    presenter, pollo, wh, _b, provider = pos
    start, resolve, _cancel, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo)
    r = _iniciar(start, conn, sid, actor)
    intent = PaymentIntentRepository(conn).get(r.data["intent_id"])
    provider.set_status(intent.provider_order_id, externo)

    res = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())

    assert not res.success and res.error_code == f"ELECTRONIC_PAYMENT_{codigo}"
    assert _estado(conn, sid) == "CHECKOUT_PENDING"
    assert _efectos(conn, sid) == _SIN_EFECTOS
    # El cajero puede cobrar de otra forma y la reserva se consume.
    assert presenter.record_payment(sale_id=sid, method="CASH", amount=Decimal("300")).success
    assert presenter.checkout_sale(sale_id=sid).success
    assert _saldo(conn, pollo, wh) == Decimal("7")


def test_aprobacion_tardia_queda_en_revision_y_no_toca_la_venta(conn, pos):
    presenter, pollo, _wh, _b, provider = pos
    start, resolve, _cancel, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo)
    r = _iniciar(start, conn, sid, actor)
    intent = PaymentIntentRepository(conn).get(r.data["intent_id"])
    provider.set_status(intent.provider_order_id, "expired")
    resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())

    provider.set_status(intent.provider_order_id, "processed", payment_id="MP-LATE",
                        status_detail="accredited")
    late = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())

    assert not late.success
    stored = PaymentIntentRepository(conn).get(intent.id)
    assert stored.status is PaymentIntentStatus.REVIEW_REQUIRED
    assert stored.provider_payment_id == "MP-LATE"
    assert _estado(conn, sid) == "CHECKOUT_PENDING"
    assert _efectos(conn, sid) == _SIN_EFECTOS


def test_cancelar_el_cobro_regresa_a_cobro(conn, pos):
    presenter, pollo, _wh, _b, provider = pos
    start, _resolve, cancel, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo)
    _iniciar(start, conn, sid, actor)

    res = cancel.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())

    assert res.error_code == "ELECTRONIC_PAYMENT_CANCELLED"
    assert _estado(conn, sid) == "CHECKOUT_PENDING"
    assert _efectos(conn, sid) == _SIN_EFECTOS


def test_sin_flag_no_se_inicia_y_la_venta_no_cambia(conn, mostrador):
    presenter, pollo, _wh, _branch = mostrador
    create_feature_flags_schema(conn)
    _M460.run(conn)
    start, *_rest, actor = _use_cases(presenter, FakePaymentProvider())
    sid = _venta_en_cobro(presenter, pollo)

    r = start.execute(conn, sale_id=sid, amount=Decimal("300"), actor_user_id=actor,
                      operation_id=new_uuid())

    assert not r.success and r.error_code == "PAYMENTS_DISABLED"
    assert _estado(conn, sid) == "CHECKOUT_PENDING"
    assert conn.execute("SELECT COUNT(*) FROM inventory_reservation WHERE status IN ('PENDING','CONFIRMED')"
                        ).fetchone()[0] == 0
