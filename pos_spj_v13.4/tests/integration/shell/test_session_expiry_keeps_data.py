"""Decisión del responsable 2026-11-20 (2): el TTL absoluto de 8 h se aplica y,
al volver al login, NO se borra nada.

Recorre el camino real del vencimiento: `SessionLockController.check()` sobre una
sesión de más de 8 h → aviso → `logout_requested` → `_logout_and_reauthenticate`
de `app.py` (revoca la sesión, suelta la ventana y vuelve al login). Después se
comprueba en la base que el turno de caja sigue abierto y la venta en curso con
sus productos sigue ahí, y que al volver a entrar el mismo cajero recupera ambos.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from backend.application.cash_register.active_shift_resolver import ActiveShiftResolver  # noqa: E402
from backend.application.sales.permissions import SalesPermissions  # noqa: E402
from backend.application.security.session_lock import SessionLockService, SessionLockState  # noqa: E402
from backend.infrastructure.db.schema.finance_schema import create_finance_schema  # noqa: E402
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema  # noqa: E402
from backend.infrastructure.db.schema.pricing_schema import create_pricing_schema  # noqa: E402
from backend.infrastructure.db.schema.products_schema import create_products_schema  # noqa: E402
from backend.infrastructure.db.schema.sales_schema import create_sales_schema  # noqa: E402
from backend.security.sessions.session_manager import SessionManager  # noqa: E402
from backend.security.sessions.session_repository import InMemorySessionRepository  # noqa: E402
from backend.security.sessions.user_session import SessionStatus  # noqa: E402
from backend.shared.ids import new_uuid  # noqa: E402
from frontend.desktop.app import _logout_and_reauthenticate  # noqa: E402
from frontend.desktop.components.dialogs import MessageDialog  # noqa: E402
from frontend.desktop.modules.sales_pos.composition import build_sales_pos_presenter  # noqa: E402
from frontend.desktop.shell.application_shell.session_lock_controller import (  # noqa: E402
    SessionLockController,
)
from tests.integration._pos_ready import open_cash_shift, stock_product  # noqa: E402


@pytest.fixture(scope="module")
def app():
    yield QApplication.instance() or QApplication([])


class _Session:
    def __init__(self, branch_id: str, user_id: str):
        self.user_id = user_id
        self.active_branch_id = branch_id
        self.is_active = True
        self._permissions = ({v for v in vars(SalesPermissions).values() if isinstance(v, str)}
                             | {"INVENTARIO.reserva.crear", "INVENTARIO.reserva.liberar",
                                "INVENTARIO.reserva.ver"})

    def tiene_permiso(self, code: str) -> bool:
        return code in self._permissions


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    for create in (create_sales_schema, create_products_schema, create_pricing_schema,
                   create_inventory_schema, create_finance_schema):
        create(c)
    c.commit()
    yield c
    c.close()


class _Signal:
    def __init__(self) -> None:
        self._slots = []

    def connect(self, slot) -> None:
        self._slots.append(slot)

    def emit(self) -> None:
        for slot in list(self._slots):
            slot()


def test_expiry_returns_to_login_without_closing_the_shift_or_losing_the_cart(
        app, conn, monkeypatch):
    branch, cashier = new_uuid(), new_uuid()
    shift_id = open_cash_shift(conn, branch_id=branch, cashier_user_id=cashier)
    product = new_uuid()
    stock_product(conn, product_id=product, branch_id=branch, quantity="10")
    presenter = build_sales_pos_presenter(conn, session_context=_Session(branch, cashier))
    sale_id = presenter.open_sale(recover=True).entity_id
    assert presenter.add_line(sale_id=sale_id, product_id=product, quantity=Decimal("2"),
                              unit_price=Decimal("45.00"),
                              product_snapshot={"name": "Pollo"}).success

    manager = SessionManager(session_repository=InMemorySessionRepository())
    session = manager.create_session(
        user_id=cashier, company_id="", branch_id=branch, workstation_id="ws",
        authentication_method="password",
        now=datetime.now(timezone.utc) - timedelta(hours=8, minutes=1))
    service = SessionLockService(session_manager=manager, verify_credentials=Mock(),
                                 credentials_repository=Mock(), idle_minutes=lambda: 30)
    controller = SessionLockController(service=service, session_id=session.session_id,
                                       user_name="Cajera")
    avisos: list[str] = []
    monkeypatch.setattr(MessageDialog, "information",
                        staticmethod(lambda _p, _t, texto: avisos.append(texto)))

    window = Mock()
    window.logout_requested = _Signal()
    window.router.current_context = SimpleNamespace(session_id=session.session_id)
    window.centralWidget.return_value = None
    coordinator = Mock()
    coordinator.logout.side_effect = manager.revoke
    coordinator.run.return_value = True           # el cajero vuelve a entrar
    qt_app = Mock()
    qt_app.quitOnLastWindowClosed.return_value = True
    window.logout_requested.connect(
        lambda: _logout_and_reauthenticate(qt_app, window, coordinator))
    controller.attach(window)

    assert controller.check() is SessionLockState.EXPIRED

    # Volvió al login: sesión vencida, ventana soltada, login de nuevo.
    assert avisos and "Inicie sesión de nuevo" in avisos[0]
    coordinator.run.assert_called_once()
    window.deleteLater.assert_called_once()
    assert manager.find(session.session_id).status in (SessionStatus.EXPIRED,
                                                       SessionStatus.REVOKED)
    # Nada se cerró ni se borró.
    estado = conn.execute("SELECT status, closed_at FROM cash_shifts WHERE id=?",
                          (shift_id,)).fetchone()
    assert estado["status"] == "OPEN" and estado["closed_at"] is None
    assert conn.execute("SELECT COUNT(*) FROM sales WHERE id=?", (sale_id,)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM sale_lines WHERE sale_id=?",
                        (sale_id,)).fetchone()[0] == 1

    # Al volver a entrar, el mismo cajero recupera su turno y su venta.
    assert ActiveShiftResolver(conn).for_cashier(cashier_user_id=cashier,
                                                 branch_id=branch).id == shift_id
    again = build_sales_pos_presenter(conn, session_context=_Session(branch, cashier))
    recuperada = again.open_sale(recover=True)
    assert recuperada.success and recuperada.entity_id == sale_id
    assert recuperada.data["recovered"] is True
