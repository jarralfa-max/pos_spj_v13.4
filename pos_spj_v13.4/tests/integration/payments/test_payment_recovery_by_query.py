"""SDLC-PAY-011 — conciliación por consulta de cobros sin resolver.

Escenarios: respuesta de creación perdida, POS reiniciado (otra conexión, sin
memoria del cobro) y webhook que nunca llega. Siempre con proveedor falso.
"""
from __future__ import annotations

import importlib
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.application.payments.recovery import (
    InAppPaymentNotifier,
    RecoverPendingPaymentIntentsUseCase,
    run_payment_recovery,
)
from backend.application.payments.use_cases import CreatePaymentIntentUseCase
from backend.domain.payments.enums import PaymentIntentStatus as S
from backend.infrastructure.payments.fake_provider import FakePaymentProvider
from backend.shared.ids import new_uuid

_M460 = importlib.import_module("migrations.standalone.460_payment_intents")
LATER = datetime.now(timezone.utc) + timedelta(minutes=10)
CASHIER = new_uuid()


class _Inbox:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def notify_resolved(self, intent) -> bool:
        key = (intent.id, intent.status.value)
        if key in self.sent:
            return False
        self.sent.append(key)
        return True


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "pagos.sqlite")


def _conn(path):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    _M460.run(c)
    return c


def _crear(conn, provider, **kw):
    return CreatePaymentIntentUseCase(provider, feature_gate=lambda *a, **k: True).execute(
        conn, operation_id=new_uuid(), aggregate_type="SALE", aggregate_id=new_uuid(),
        branch_id=new_uuid(), channel="POS", method="POINT", purpose="FULL",
        amount=Decimal("150.00"), actor_user_id=CASHIER, **kw)


def test_respuesta_perdida_se_resuelve_por_consulta_sin_crear_otro_cobro(db):
    provider = FakePaymentProvider(fail_next_create=True)
    conn = _conn(db)
    intent = _crear(conn, provider).intent
    assert intent.status is S.UNKNOWN and intent.provider_order_id is None
    provider.approve_by_reference(intent.external_reference, payment_id="PAY-1")
    creados = len(provider.create_calls)

    inbox = _Inbox()
    report = RecoverPendingPaymentIntentsUseCase(provider, notifier=inbox).execute(conn, now=LATER)
    assert report.resolved == [intent.id]
    assert len(provider.create_calls) == creados        # nunca vuelve a crear
    fila = conn.execute("SELECT status, provider_payment_id FROM payment_intents WHERE id=?",
                        (intent.id,)).fetchone()
    assert tuple(fila) == ("APPROVED", "PAY-1")
    assert inbox.sent == [(intent.id, "APPROVED")]

    # Segunda corrida: nada abierto, nada que avisar otra vez.
    again = RecoverPendingPaymentIntentsUseCase(provider, notifier=inbox).execute(conn, now=LATER)
    assert again.checked == 0 and inbox.sent == [(intent.id, "APPROVED")]


def test_pos_reiniciado_y_webhook_que_nunca_llega(db):
    provider = FakePaymentProvider()
    antes = _conn(db)
    aprobado = _crear(antes, provider).intent
    rechazado = _crear(antes, provider).intent
    sigue = _crear(antes, provider).intent
    antes.close()                                        # el POS se cierra

    provider.set_status(aprobado.provider_order_id, "processed", payment_id="PAY-9",
                        status_detail="accredited")
    provider.set_status(rechazado.provider_order_id, "failed")

    despues = _conn(db)                                  # el POS vuelve a abrir
    report = RecoverPendingPaymentIntentsUseCase(provider, notifier=_Inbox()).execute(
        despues, now=LATER)
    assert sorted(report.resolved) == sorted([aprobado.id, rechazado.id])
    assert report.still_open == [sigue.id]
    estados = dict(despues.execute("SELECT id, status FROM payment_intents").fetchall())
    assert estados == {aprobado.id: "APPROVED", rechazado.id: "REJECTED", sigue.id: "PENDING"}


def test_lo_recien_tocado_espera_y_bajo_demanda_se_consulta_ya(db):
    provider = FakePaymentProvider()
    conn = _conn(db)
    intent = _crear(conn, provider).intent
    provider.approve_by_reference(intent.external_reference, payment_id="PAY-2")
    # Dentro del margen de gracia, el ciclo periódico no lo toca …
    assert RecoverPendingPaymentIntentsUseCase(provider, notifier=_Inbox()).execute(
        conn).checked == 0
    # … pero «recuperar estado» de ESA intención sí.
    report = RecoverPendingPaymentIntentsUseCase(provider, notifier=_Inbox()).execute(
        conn, intent_id=intent.id)
    assert report.resolved == [intent.id]


def test_proveedor_caido_no_cambia_nada(db):
    provider = FakePaymentProvider()
    conn = _conn(db)
    intent = _crear(conn, provider).intent

    class _Caido(FakePaymentProvider):
        def get_order(self, **kw):
            from backend.domain.payments.ports import PaymentProviderUnavailableError
            raise PaymentProviderUnavailableError("sin red")

    report = RecoverPendingPaymentIntentsUseCase(_Caido(), notifier=_Inbox()).execute(
        conn, intent_id=intent.id)
    assert report.failed == [intent.id]
    assert conn.execute("SELECT status FROM payment_intents").fetchone()[0] == "PENDING"


def test_aviso_en_la_campana_una_sola_vez(db):
    conn = _conn(db)
    for numero in ("041_notification_inbox", "089_notification_inbox_dedupe_key"):
        importlib.import_module(f"migrations.standalone.{numero}").run(conn)
    provider = FakePaymentProvider()
    intent = _crear(conn, provider).intent
    provider.approve_by_reference(intent.external_reference, payment_id="PAY-3")
    notifier = InAppPaymentNotifier(conn)
    RecoverPendingPaymentIntentsUseCase(provider, notifier=notifier).execute(
        conn, intent_id=intent.id)
    from backend.infrastructure.db.repositories.payments.payment_intent_repository import (
        PaymentIntentRepository,
    )
    assert not notifier.notify_resolved(PaymentIntentRepository(conn).get(intent.id))
    filas = conn.execute("SELECT empleado_id, tipo FROM notification_inbox").fetchall()
    assert [tuple(f) for f in filas] == [(CASHIER, "PAYMENT_LATE_RESULT")]


def test_el_ciclo_no_construye_proveedor_sin_cobros_abiertos(db):
    conn = _conn(db)

    def factory(_):
        raise AssertionError("no debió construirse")
    assert run_payment_recovery(conn, factory) is None
    _crear(conn, FakePaymentProvider())

    def sin_credencial(_):
        raise RuntimeError("Mercado Pago no está dado de alta")
    assert run_payment_recovery(conn, sin_credencial) is None
