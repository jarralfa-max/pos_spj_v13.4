"""SDLC-ORD-008 — abrir un aviso de la campana lleva al pedido, no sólo lo marca leído.

Antes: `NotificationInboxFeed` conectaba `notification_activated` sólo a
`mark_read` y armaba `NotificationItem` sin leer `datos`, así que el `order_id`
/ `delivery_job_id` que guarda la alerta nunca se usaba.
"""
import sqlite3

from backend.application.notifications.user_inbox_service import UserInboxService
from backend.domain.orders_delivery.policies.notification_policy import (
    DELIVERY_FAILED_ALERT_TYPE,
    NOTICE_FAILED_ALERT_TYPE,
)
from backend.infrastructure.notifications.in_app_inbox_repository import InAppInboxRepository
from frontend.desktop.components.tables import ColumnSpec
from frontend.desktop.components.worklist_page import WorklistPage
from frontend.desktop.modules.orders_delivery.orders_delivery_view import OrdersDeliveryView
from frontend.desktop.modules.orders_delivery.presenters.orders_list_presenter import (
    OrdersTableModel,
)
from frontend.desktop.shell.application_shell.notification_drawer import NotificationDrawer
from frontend.desktop.shell.application_shell.notification_inbox_feed import (
    NotificationInboxFeed,
)
from frontend.desktop.shell.router.errors import NavigationDeniedError
from tests.ui.shell.test_notification_inbox_feed import _conn


class _View:
    def __init__(self, opened: bool = True):
        self.calls = []
        self._opened = opened

    def open_record(self, page_id, record_id):
        self.calls.append((page_id, record_id))
        return self._opened


class _Result:
    def __init__(self, view):
        self.view = view


class _Navigator:
    def __init__(self, view=None, error=None):
        self.routes = []
        self.view = view or _View()
        self.error = error

    def __call__(self, route_id):
        self.routes.append(route_id)
        if self.error:
            raise self.error
        return _Result(self.view)


def _feed(conn, navigator):
    drawer = NotificationDrawer()
    feed = NotificationInboxFeed(UserInboxService(conn), "ana")
    feed.attach(drawer, navigate=navigator)
    feed.refresh()
    return drawer, feed


def _deliver(conn, kind, data):
    InAppInboxRepository(conn).deliver(recipient_user_id="ana", kind=kind, title="Aviso",
                                       body="cuerpo", data=data)
    conn.commit()


def _activate(drawer):
    notification_id = drawer.all_notifications()[0].notification_id
    drawer.notification_activated.emit(notification_id)


def test_failed_delivery_alert_opens_the_failed_delivery_record():
    conn = _conn()
    _deliver(conn, DELIVERY_FAILED_ALERT_TYPE, {"delivery_job_id": "job-1", "order_id": "ord-1"})
    navigator = _Navigator()
    drawer, _ = _feed(conn, navigator)

    _activate(drawer)

    assert navigator.routes == ["orders_delivery.workspace"]
    assert navigator.view.calls == [("orders_failed_deliveries", "job-1")]
    assert UserInboxService(conn).unread_count("ana") == 0


def test_customer_notice_alert_opens_the_order():
    conn = _conn()
    _deliver(conn, NOTICE_FAILED_ALERT_TYPE, {"order_id": "ord-9"})
    navigator = _Navigator()
    drawer, _ = _feed(conn, navigator)

    _activate(drawer)

    assert navigator.view.calls == [("orders_all", "ord-9")]


def test_notice_without_known_target_only_marks_read():
    conn = _conn()
    _deliver(conn, "CRM", {"order_id": "no-es-de-pedidos"})
    navigator = _Navigator()
    drawer, _ = _feed(conn, navigator)

    _activate(drawer)

    assert navigator.routes == []
    assert UserInboxService(conn).unread_count("ana") == 0


def test_denied_navigation_still_marks_read_without_raising():
    conn = _conn()
    _deliver(conn, DELIVERY_FAILED_ALERT_TYPE, {"delivery_job_id": "job-1"})
    navigator = _Navigator(error=NavigationDeniedError("sin permiso"))
    drawer, _ = _feed(conn, navigator)

    _activate(drawer)

    assert navigator.routes == ["orders_delivery.workspace"]
    assert UserInboxService(conn).unread_count("ana") == 0


class _Page(WorklistPage):
    columns = [ColumnSpec("Folio")]
    searchable = False
    paginated = False

    def _load(self):
        self.set_table(OrdersTableModel(rows=[["A"], ["B"]], row_ids=["job-a", "job-b"], total=2))


def test_orders_view_selects_the_exact_record_on_its_page():
    view = OrdersDeliveryView(has_permission=lambda code: True,
                              page_builder=lambda page_id: _Page(None))

    assert view.open_record("orders_failed_deliveries", "job-b") is True
    assert view.active_route == "orders_failed_deliveries"
    assert view.stack.currentWidget().selected_id() == "job-b"
    assert view.open_record("orders_failed_deliveries", "otra-sucursal") is False


def test_orders_view_does_not_open_a_page_the_user_cannot_see():
    view = OrdersDeliveryView(has_permission=lambda code: code != "DELIVERY.falla.registrar",
                              page_builder=lambda page_id: _Page(None))
    antes = view.active_route

    assert view.open_record("orders_failed_deliveries", "job-a") is False
    assert view.active_route == antes
