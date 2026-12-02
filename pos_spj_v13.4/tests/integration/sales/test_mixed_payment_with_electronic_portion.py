"""SDLC-PAY-016 — pago mixto con porción electrónica: 500 = 200 efectivo + 300 MP.

- éxito: la venta se completa con los dos pagos;
- rechazo: la venta no se completa; lo ya cobrado sigue registrado y su
  compensación es explícita (anular el pago o cobrar el resto de otra forma);
- aprobación tardía: queda en revisión y no se aplica sobre una venta ya
  cobrada de otra forma;
- un pago electrónico aprobado nunca se borra (ni anulándolo ni cancelando).

Proveedor FALSO; nunca se habla con Mercado Pago.
"""
from __future__ import annotations

from decimal import Decimal

from backend.domain.payments.enums import PaymentIntentStatus
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.shared.ids import new_uuid
from tests.integration.sales.test_sale_waits_for_electronic_payment import (  # noqa: F401
    _efectos,
    _estado,
    _use_cases,
    _venta_en_cobro,
    bus,
    conn,
    mostrador,
    pos,
)


def _pagos(conn, sid):
    return sorted((m, Decimal(a)) for m, a in conn.execute(
        "SELECT method, amount FROM sale_payments WHERE sale_id=?", (sid,)))


def _mixta(conn, pos, *, electronico_primero=False):
    presenter, pollo, _wh, _b, provider = pos
    start, resolve, cancel, actor = _use_cases(presenter, provider)
    sid = _venta_en_cobro(presenter, pollo, cantidad="5")
    assert presenter.get_sale(sid).total == Decimal("500")
    if not electronico_primero:
        assert presenter.record_payment(sale_id=sid, method="CASH",
                                        amount=Decimal("200")).success
    r = start.execute(conn, sale_id=sid, amount=Decimal("300"), actor_user_id=actor,
                      operation_id=new_uuid())
    assert r.success, r.message
    intent = PaymentIntentRepository(conn).get(r.data["intent_id"])
    return presenter, provider, resolve, actor, sid, intent


def test_exito_completa_con_efectivo_y_mercado_pago(conn, pos):
    presenter, provider, resolve, actor, sid, intent = _mixta(conn, pos)
    provider.set_status(intent.provider_order_id, "processed", payment_id="MP-500300",
                        status_detail="accredited")
    res = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())
    assert res.success, res.message
    assert _estado(conn, sid) == "COMPLETED"
    assert _pagos(conn, sid) == [("CASH", Decimal("200")), ("MERCADO_PAGO", Decimal("300"))]


def test_rechazo_no_completa_y_la_compensacion_es_explicita(conn, pos):
    presenter, provider, resolve, actor, sid, intent = _mixta(conn, pos)
    provider.set_status(intent.provider_order_id, "failed")
    res = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())

    assert not res.success and _estado(conn, sid) == "CHECKOUT_PENDING"
    assert _efectos(conn, sid)["completed"] == 0
    assert _pagos(conn, sid) == [("CASH", Decimal("200"))]
    # Compensación explícita: anular el efectivo dice qué devolver.
    pago = presenter.get_sale(sid).payments[0]
    anulado = presenter.void_payment(sale_id=sid, payment_id=pago.id, reason="cliente se fue")
    assert anulado.success, anulado.message
    assert _pagos(conn, sid) == []


def test_aprobacion_tardia_no_se_aplica_a_una_venta_cobrada_de_otra_forma(conn, pos):
    presenter, provider, resolve, actor, sid, intent = _mixta(conn, pos)
    provider.set_status(intent.provider_order_id, "expired")
    resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())
    assert presenter.record_payment(sale_id=sid, method="CASH", amount=Decimal("300")).success
    assert presenter.checkout_sale(sale_id=sid).success

    provider.set_status(intent.provider_order_id, "processed", payment_id="MP-TARDE",
                        status_detail="accredited")
    late = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())

    assert not late.success
    assert PaymentIntentRepository(conn).get(intent.id).status \
        is PaymentIntentStatus.REVIEW_REQUIRED
    assert _pagos(conn, sid) == [("CASH", Decimal("200")), ("CASH", Decimal("300"))]
    assert _efectos(conn, sid)["completed"] == 1


def test_un_pago_electronico_aprobado_nunca_se_borra(conn, pos):
    presenter, provider, resolve, actor, sid, intent = _mixta(conn, pos,
                                                               electronico_primero=True)
    provider.set_status(intent.provider_order_id, "processed", payment_id="MP-KEEP1",
                        status_detail="accredited")
    res = resolve.execute(conn, sale_id=sid, actor_user_id=actor, operation_id=new_uuid())
    assert res.success and res.data["outstanding"] == Decimal("200")
    assert _estado(conn, sid) == "CHECKOUT_PENDING"

    mp = next(p for p in presenter.get_sale(sid).payments if p.method == "MERCADO_PAGO")
    assert not presenter.void_payment(sale_id=sid, payment_id=mp.id, reason="error").success
    assert not presenter.cancel_sale(sale_id=sid, reason="se arrepintió").success
    assert _pagos(conn, sid) == [("MERCADO_PAGO", Decimal("300"))]

    # El resto en efectivo completa la venta.
    assert presenter.record_payment(sale_id=sid, method="CASH", amount=Decimal("200")).success
    assert presenter.checkout_sale(sale_id=sid).success
