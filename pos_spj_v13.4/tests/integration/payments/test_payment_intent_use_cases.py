"""SDLC-PAY-007 — intención de pago persistida, idempotente y con proveedor falso.

Nunca habla con Mercado Pago: el proveedor es `FakePaymentProvider`.
"""
from __future__ import annotations

import importlib
import sqlite3
from decimal import Decimal

import pytest

from backend.application.payments.use_cases import (
    PAYMENTS_FEATURE_FLAG,
    CancelPaymentIntentUseCase,
    CreatePaymentIntentUseCase,
    RefreshPaymentIntentUseCase,
)
from backend.domain.payments.enums import PaymentIntentStatus as S
from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
    PaymentIntentRepository,
)
from backend.infrastructure.db.schema.feature_flags_schema import create_feature_flags_schema
from backend.infrastructure.payments.fake_provider import FakePaymentProvider
from backend.shared.ids import new_uuid

_M460 = importlib.import_module("migrations.standalone.460_payment_intents")


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    create_feature_flags_schema(c)
    _M460.run(c)
    yield c
    c.close()


def _encender(conn, branch_id):
    flag = conn.execute("SELECT id FROM ff_flags WHERE code=?",
                        (PAYMENTS_FEATURE_FLAG,)).fetchone()
    conn.execute(
        "INSERT INTO ff_rules (id, flag_id, scope_type, scope_id, enabled, rollout_percentage,"
        " active, created_at, updated_at) VALUES (?,?,'BRANCH',?,1,100,1,'x','x')",
        (new_uuid(), flag[0], branch_id))
    conn.commit()


def _crear(conn, provider, *, branch, operation_id=None, amount="300.00", sale="sale-1"):
    return CreatePaymentIntentUseCase(provider).execute(
        conn, operation_id=operation_id or new_uuid(), aggregate_type="SALE",
        aggregate_id=sale, branch_id=branch, channel="POS", method="POINT", purpose="FULL",
        amount=Decimal(amount), actor_user_id="cajero")


def test_la_migracion_crea_la_tabla_y_siembra_el_flag_apagado(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(payment_intents)")}
    assert {"id", "operation_id", "idempotency_key", "aggregate_type", "aggregate_id",
            "branch_id", "amount", "currency", "status", "provider_order_id",
            "provider_payment_id", "version"} <= cols
    fila = conn.execute("SELECT default_enabled FROM ff_flags WHERE code=?",
                        (PAYMENTS_FEATURE_FLAG,)).fetchone()
    assert fila[0] == 0
    _M460.run(conn)   # idempotente


def test_sin_flag_encendido_para_la_sucursal_no_se_crea(conn):
    provider = FakePaymentProvider()
    r = _crear(conn, provider, branch=new_uuid())
    assert not r.success and r.code == "PAYMENTS_DISABLED"
    assert provider.created == []
    assert conn.execute("SELECT COUNT(*) FROM payment_intents").fetchone()[0] == 0


def test_crea_la_intencion_con_importe_decimal_congelado(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    r = _crear(conn, provider, branch=branch, amount="300.10")
    assert r.success, r.message
    intent = PaymentIntentRepository(conn).get(r.intent.id)
    assert intent.status is S.PENDING
    assert intent.amount == Decimal("300.10")
    assert conn.execute("SELECT amount FROM payment_intents").fetchone()[0] == "300.10"
    assert intent.provider_order_id == provider.created[0]["provider_order_id"]
    assert provider.created[0]["idempotency_key"] == intent.idempotency_key
    assert intent.id[14] == "7"   # UUIDv7


def test_repetir_la_operacion_devuelve_la_misma_intencion(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    op = new_uuid()
    a = _crear(conn, provider, branch=branch, operation_id=op)
    b = _crear(conn, provider, branch=branch, operation_id=op)
    assert b.success and b.replayed and b.intent.id == a.intent.id
    assert len(provider.created) == 1
    c = _crear(conn, provider, branch=branch, operation_id=op, amount="10.00")
    assert not c.success and c.code == "IDEMPOTENCY_CONFLICT"


def test_una_sola_intencion_viva_por_venta(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    assert _crear(conn, provider, branch=branch).success
    r = _crear(conn, provider, branch=branch)
    assert not r.success and r.code == "INTENT_ALREADY_OPEN"


def test_timeout_del_proveedor_deja_desconocido_y_la_consulta_lo_resuelve(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider(fail_next_create=True)
    r = _crear(conn, provider, branch=branch)
    assert r.success and r.intent.status is S.UNKNOWN
    # El proveedor sí creó la orden; la consulta por referencia la encuentra.
    provider.approve_by_reference(r.intent.external_reference, payment_id="PAY-77")
    refresh = RefreshPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    assert refresh.success, refresh.message
    intent = PaymentIntentRepository(conn).get(r.intent.id)
    assert intent.status is S.APPROVED and intent.provider_payment_id == "PAY-77"


def test_un_reintento_tras_timeout_reusa_la_clave_de_idempotencia(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider(fail_next_create=True)
    op = new_uuid()
    r = _crear(conn, provider, branch=branch, operation_id=op)
    assert r.intent.status is S.UNKNOWN
    again = _crear(conn, provider, branch=branch, operation_id=op)
    assert again.intent.id == r.intent.id
    keys = {c["idempotency_key"] for c in provider.create_calls}
    assert keys == {r.intent.idempotency_key}


def test_un_rechazo_tardio_no_retrocede_la_aprobacion_persistida(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    r = _crear(conn, provider, branch=branch)
    order = r.intent.provider_order_id
    provider.set_status(order, "processed", payment_id="PAY-1")
    RefreshPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    provider.set_status(order, "failed")
    late = RefreshPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    assert late.success and not late.changed
    assert PaymentIntentRepository(conn).get(r.intent.id).status is S.APPROVED


def test_monto_manipulado_en_el_proveedor_queda_en_revision(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    r = _crear(conn, provider, branch=branch)
    provider.set_status(r.intent.provider_order_id, "processed", payment_id="PAY-1",
                        amount=Decimal("1.00"))
    res = RefreshPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    assert not res.success and res.code == "PROVIDER_MISMATCH"
    assert PaymentIntentRepository(conn).get(r.intent.id).status is S.REVIEW_REQUIRED


def test_cancelar_una_intencion_abierta(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    r = _crear(conn, provider, branch=branch)
    res = CancelPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    assert res.success, res.message
    assert PaymentIntentRepository(conn).get(r.intent.id).status is S.CANCELLED
    # liberada: la venta puede abrir otra intención
    assert _crear(conn, provider, branch=branch).success


def test_cancelar_no_borra_un_pago_que_el_proveedor_ya_aprobo(conn):
    branch = new_uuid()
    _encender(conn, branch)
    provider = FakePaymentProvider()
    r = _crear(conn, provider, branch=branch)
    provider.set_status(r.intent.provider_order_id, "processed", payment_id="PAY-5")
    res = CancelPaymentIntentUseCase(provider).execute(conn, intent_id=r.intent.id)
    assert not res.success and res.code == "ALREADY_APPROVED"
    assert PaymentIntentRepository(conn).get(r.intent.id).status is S.APPROVED


def test_dos_guardados_concurrentes_no_se_pisan(conn):
    from backend.domain.payments.exceptions import PaymentIntentConcurrencyError

    branch = new_uuid()
    _encender(conn, branch)
    r = _crear(conn, FakePaymentProvider(), branch=branch)
    repo = PaymentIntentRepository(conn)
    a, b = repo.get(r.intent.id), repo.get(r.intent.id)
    a.expire(); repo.save(a)
    b.cancel()
    with pytest.raises(PaymentIntentConcurrencyError):
        repo.save(b)
