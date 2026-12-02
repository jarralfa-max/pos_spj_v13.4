"""SDLC-PAY-007 — estados internos y capa anticorrupción de la intención de pago.

Un estado externo tardío nunca retrocede uno confirmado; un estado externo que
no se reconoce queda como DESCONOCIDO (se resuelve por consulta), nunca como
aprobado ni rechazado.
"""
from decimal import Decimal

import pytest

from backend.domain.payments.entities import PaymentIntent
from backend.domain.payments.enums import (
    PaymentChannel, PaymentIntentStatus, PaymentMethod, PaymentPurpose,
)
from backend.domain.payments.exceptions import PaymentConfirmationMismatchError
from backend.domain.payments.ports import ProviderPaymentSnapshot
from backend.infrastructure.payments.mercado_pago_status_acl import translate_status

S = PaymentIntentStatus


def _intent(amount="300.00"):
    intent = PaymentIntent.create(
        aggregate_type="SALE", aggregate_id="sale-1", channel=PaymentChannel.POS,
        method=PaymentMethod.POINT, purpose=PaymentPurpose.FULL, amount=Decimal(amount))
    intent.mark_pending(provider_order_id="ORD-1")
    return intent


def _snap(intent, status, *, payment_id="PAY-1", amount=None, currency="MXN", ref=None):
    return ProviderPaymentSnapshot(
        provider_order_id="ORD-1", status=status, external_status=status.value.lower(),
        provider_payment_id=payment_id,
        amount=Decimal(amount) if amount is not None else intent.amount,
        currency=currency, external_reference=ref or intent.external_reference)


def test_existe_el_estado_desconocido():
    assert S("UNKNOWN") is S.UNKNOWN


def test_aprobado_desde_esperando():
    intent = _intent()
    assert intent.apply_provider_snapshot(_snap(intent, S.APPROVED)) is True
    assert intent.status is S.APPROVED
    assert intent.provider_payment_id == "PAY-1"


def test_un_rechazo_tardio_no_retrocede_una_aprobacion():
    intent = _intent()
    intent.apply_provider_snapshot(_snap(intent, S.APPROVED))
    for tardio in (S.PENDING, S.REJECTED, S.CANCELLED, S.EXPIRED, S.UNKNOWN):
        assert intent.apply_provider_snapshot(_snap(intent, tardio)) is False
        assert intent.status is S.APPROVED


def test_desconocido_se_resuelve_despues_por_consulta():
    intent = _intent()
    assert intent.apply_provider_snapshot(_snap(intent, S.UNKNOWN)) is True
    assert intent.status is S.UNKNOWN
    assert intent.apply_provider_snapshot(_snap(intent, S.APPROVED)) is True
    assert intent.status is S.APPROVED


def test_una_aprobacion_que_llega_despues_de_expirar_queda_en_revision():
    """El dinero ya se cobró: no se aplica solo ni se pierde."""
    intent = _intent()
    intent.apply_provider_snapshot(_snap(intent, S.EXPIRED))
    assert intent.apply_provider_snapshot(_snap(intent, S.APPROVED, payment_id="PAY-9")) is True
    assert intent.status is S.REVIEW_REQUIRED
    assert intent.provider_payment_id == "PAY-9"


def test_una_aprobacion_con_otro_monto_no_aprueba():
    intent = _intent()
    with pytest.raises(PaymentConfirmationMismatchError):
        intent.apply_provider_snapshot(_snap(intent, S.APPROVED, amount="299.99"))
    assert intent.status is S.PENDING


def test_una_aprobacion_de_otra_intencion_no_aprueba():
    intent = _intent()
    with pytest.raises(PaymentConfirmationMismatchError):
        intent.apply_provider_snapshot(_snap(intent, S.APPROVED, ref="otra"))
    assert intent.status is S.PENDING


@pytest.mark.parametrize("externo, detalle, interno", [
    ("created", None, S.PENDING), ("at_terminal", None, S.PENDING),
    ("processing", None, S.PENDING), ("action_required", None, S.PENDING),
    ("pending", None, S.PENDING), ("in_process", None, S.PENDING),
    ("processed", "accredited", S.APPROVED), ("approved", None, S.APPROVED),
    ("processed", "partially_refunded", S.REVIEW_REQUIRED),
    ("failed", None, S.REJECTED), ("rejected", None, S.REJECTED),
    ("canceled", None, S.CANCELLED), ("cancelled", None, S.CANCELLED),
    ("expired", None, S.EXPIRED), ("refunded", None, S.REFUNDED),
    ("charged_back", None, S.REVIEW_REQUIRED), ("in_mediation", None, S.REVIEW_REQUIRED),
    ("algo_nuevo", None, S.UNKNOWN), ("", None, S.UNKNOWN), (None, None, S.UNKNOWN),
    ("APPROVED", None, S.APPROVED),
])
def test_tabla_explicita_de_estados_externos(externo, detalle, interno):
    assert translate_status(externo, detalle) is interno
