"""SDLC-ORD-011 — avisos de Pedidos configurables por sucursal, destinatarios por permiso.

Decisiones del responsable (2026-11-21):
1. Sí se ajustan los avisos de Pedidos por sucursal.
2. La alerta de entrega fallida la recibe quien tenga `DELIVERY.alertas.ver` en
   esa sucursal (antes: el texto de rol `admin`/`gerente`, fuera del RBAC).

Por defecto todo se comporta igual que antes: mismos textos, todos encendidos.
"""

from __future__ import annotations

import importlib

import pytest

from backend.application.orders_delivery.authorization import OrdersDeliveryAuthorizationPolicy
from backend.application.orders_delivery.queries.delivery_settings_query_service import (
    DeliverySettingsQueryService,
)
from backend.application.orders_delivery.use_cases.delivery_settings_use_cases import (
    UpdateDeliveryNotificationSettingsUseCase,
)
from backend.application.orders_delivery.use_cases.dispatch_use_cases import (
    ConfirmArrivalUseCase,
    DispatchDeliveryJobUseCase,
    MarkInTransitUseCase,
    RecordDeliveryAttemptUseCase,
)
from backend.domain.orders_delivery.events import DeliveryEvents
from backend.domain.orders_delivery.policies.notification_policy import (
    DELIVERY_FAILED_ALERT_TYPE,
    NOTICE_FAILED_ALERT_TYPE,
)
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
from backend.infrastructure.db.schema.orders_delivery_schema import create_orders_delivery_schema
from backend.infrastructure.integrations.orders_delivery_notice_outbox import (
    OrdersDeliveryNoticeOutbox,
)
from backend.shared.ids import new_uuid
from tests.integration._audit_trail_table import create_audit_logs_table
from tests.integration._born_clean_db import make_db
from tests.integration.test_orders_delivery_dispatch_notifications import (
    _allow_all,
    _dispatch_ready_job,
    _FakeWhatsAppClient,
)

M423 = importlib.import_module("migrations.standalone.423_delivery_alerts_permission_grant")


@pytest.fixture
def conn():
    connection = make_db()
    create_orders_delivery_schema(connection)
    create_audit_logs_table(connection)
    create_inventory_schema(connection)
    M423.run(connection)
    yield connection
    connection.close()


def _user(conn, *, rol: str, branch_id: str) -> str:
    user_id = new_uuid()
    conn.execute(
        "INSERT INTO usuarios (id, nombre, usuario, password_hash, rol, sucursal_id, activo)"
        " VALUES (?,?,?,?,?,?,1)",
        (user_id, rol, f"{rol}-{user_id[-8:]}", "hash", rol, branch_id))
    conn.commit()
    return user_id


def _role_id(conn, nombre):
    fila = conn.execute("SELECT id FROM roles WHERE lower(nombre)=?", (nombre,)).fetchone()
    if fila is None:
        role_id = new_uuid()
        conn.execute("INSERT INTO roles (id, nombre) VALUES (?, ?)", (role_id, nombre))
        conn.commit()
        return role_id
    return fila[0]


def _alert_recipients(conn, tipo=DELIVERY_FAILED_ALERT_TYPE) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT empleado_id FROM notification_inbox WHERE tipo=?", (tipo,)).fetchall()}


def _fail_delivery(conn, branch_id, whatsapp=None):
    job_id, _ = _dispatch_ready_job(conn, branch_id=branch_id)
    DispatchDeliveryJobUseCase(_allow_all(), whatsapp_client=_FakeWhatsAppClient()).execute(
        conn, delivery_job_id=job_id, actor_user_id=new_uuid(), operation_id=new_uuid())
    for uc in (MarkInTransitUseCase, ConfirmArrivalUseCase):
        uc(_allow_all()).execute(conn, delivery_job_id=job_id, actor_user_id=new_uuid(),
                                 operation_id=new_uuid())
    return RecordDeliveryAttemptUseCase(
        _allow_all(), whatsapp_client=whatsapp or _FakeWhatsAppClient()).execute(
        conn, delivery_job_id=job_id, successful=False, actor_user_id=new_uuid(),
        operation_id=new_uuid(), failure_reason="CUSTOMER_NOT_HOME")


def _settings(conn, branch_id, *, customer_notices=None, internal_alerts=None,
              authorization=None):
    return UpdateDeliveryNotificationSettingsUseCase(authorization or _allow_all()).execute(
        conn, branch_id=branch_id, customer_notices=customer_notices or {},
        internal_alerts=internal_alerts or {}, actor_user_id=new_uuid(),
        operation_id=new_uuid())


class TestRecipientsByPermission:
    def test_migration_grants_alerts_permission_to_manager_and_is_idempotent(self, conn):
        M423.run(conn)
        filas = conn.execute(
            "SELECT lower(r.nombre) FROM rol_permisos rp JOIN roles r ON r.id = rp.rol_id"
            " WHERE upper(rp.modulo)='DELIVERY' AND lower(rp.accion)='alertas.ver'"
            " AND rp.permitido=1").fetchall()
        nombres = [f[0] for f in filas]
        assert "gerente" in nombres
        assert len(nombres) == len(set(nombres))

    def test_holder_in_the_branch_receives_holder_elsewhere_does_not(self, conn):
        branch_a, branch_b = new_uuid(), new_uuid()
        gerente_a = _user(conn, rol="gerente", branch_id=branch_a)
        _user(conn, rol="gerente", branch_id=branch_b)
        _user(conn, rol="cajero", branch_id=branch_a)  # sin el permiso

        assert _fail_delivery(conn, branch_a).success

        assert _alert_recipients(conn) == {gerente_a}

    def test_role_text_alone_no_longer_grants_the_alert(self, conn):
        branch = new_uuid()
        role_id = _role_id(conn, "gerente")
        conn.execute("DELETE FROM rol_permisos WHERE rol_id=? AND lower(accion)='alertas.ver'",
                     (role_id,))
        conn.commit()
        _user(conn, rol="gerente", branch_id=branch)

        assert _fail_delivery(conn, branch).success

        assert _alert_recipients(conn) == set()

    def test_customer_notice_dead_letter_alert_also_goes_by_permission(self, conn):
        branch_a, branch_b = new_uuid(), new_uuid()
        gerente_a = _user(conn, rol="gerente", branch_id=branch_a)
        _user(conn, rol="gerente", branch_id=branch_b)

        OrdersDeliveryNoticeOutbox(conn)._alert_branch(
            {"branch_id": branch_a, "order_id": new_uuid(), "body": "Va en camino"}, "caído")

        assert _alert_recipients(conn, NOTICE_FAILED_ALERT_TYPE) == {gerente_a}


class TestNotificationSettingsByBranch:
    def test_defaults_match_the_previous_fixed_policy(self, conn):
        ajustes = DeliverySettingsQueryService(conn).notification_settings(new_uuid())
        assert ajustes.customer_enabled(DeliveryEvents.DISPATCHED)
        assert "va en camino" in ajustes.customer_template(DeliveryEvents.DISPATCHED)
        assert ajustes.alert_enabled(DELIVERY_FAILED_ALERT_TYPE)

    def test_customer_notice_can_be_turned_off_in_one_branch_only(self, conn):
        branch_a, branch_b = new_uuid(), new_uuid()
        assert _settings(conn, branch_a, customer_notices={
            DeliveryEvents.DISPATCHED: {"enabled": False}}).success
        for branch, esperado in ((branch_a, 0), (branch_b, 1)):
            job_id, _ = _dispatch_ready_job(conn, branch_id=branch)
            fake = _FakeWhatsAppClient()
            DispatchDeliveryJobUseCase(_allow_all(), whatsapp_client=fake).execute(
                conn, delivery_job_id=job_id, actor_user_id=new_uuid(), operation_id=new_uuid())
            assert len(fake.sent) == esperado

    def test_custom_template_is_used_with_the_order_number(self, conn):
        branch = new_uuid()
        assert _settings(conn, branch, customer_notices={DeliveryEvents.DISPATCHED: {
            "enabled": True, "template": "Pedido {order_number}: ya salió."}}).success
        job_id, _ = _dispatch_ready_job(conn, branch_id=branch)
        fake = _FakeWhatsAppClient()
        DispatchDeliveryJobUseCase(_allow_all(), whatsapp_client=fake).execute(
            conn, delivery_job_id=job_id, actor_user_id=new_uuid(), operation_id=new_uuid())
        assert fake.sent[0]["message"].startswith("Pedido ")
        assert fake.sent[0]["message"].endswith(": ya salió.")

    def test_template_with_unknown_placeholder_is_rejected_and_empty_restores_default(self, conn):
        branch = new_uuid()
        malo = _settings(conn, branch, customer_notices={DeliveryEvents.COMPLETED: {
            "enabled": True, "template": "Hola {cliente}"}})
        assert not malo.success and malo.error_code == "INVALID_DELIVERY_SETTING"
        assert _settings(conn, branch, customer_notices={DeliveryEvents.COMPLETED: {
            "enabled": True, "template": "Entregado {order_number}"}}).success
        assert _settings(conn, branch, customer_notices={DeliveryEvents.COMPLETED: {
            "enabled": True, "template": "  "}}).success
        ajustes = DeliverySettingsQueryService(conn).notification_settings(branch)
        assert "fue entregado" in ajustes.customer_template(DeliveryEvents.COMPLETED)

    def test_failed_delivery_alert_can_be_turned_off_per_branch(self, conn):
        branch = new_uuid()
        _user(conn, rol="gerente", branch_id=branch)
        assert _settings(conn, branch, internal_alerts={DELIVERY_FAILED_ALERT_TYPE: False}).success

        assert _fail_delivery(conn, branch).success

        assert _alert_recipients(conn) == set()

    def test_updating_requires_the_notifications_permission(self, conn):
        sin_permiso = OrdersDeliveryAuthorizationPolicy(
            type("_Nadie", (), {"has_permission": lambda self, u, c: False})())
        result = _settings(conn, new_uuid(), internal_alerts={DELIVERY_FAILED_ALERT_TYPE: False},
                           authorization=sin_permiso)
        assert not result.success and result.error_code == "PERMISSION_DENIED"
