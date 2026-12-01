"""SDLC-ARQ-IDEM-001 — el POS conserva la clave de cada intención entre clics.

El presentador generaba un `operation_id` nuevo por llamada; ahora el diálogo de
cobro pide una clave por línea de pago y una para «iniciar cobro», y las
reenvía en cada «Confirmar».
"""
from __future__ import annotations

import os
from decimal import Decimal
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from backend.shared.ids import validate_uuidv7
from frontend.desktop.modules.sales_pos.sales_pos_presenter import SalesPosPresenter

QtWidgets = pytest.importorskip(
    "PyQt5.QtWidgets", reason="PyQt5 desktop runtime unavailable", exc_type=ImportError)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


# ── presentador ──────────────────────────────────────────────────────────

def _presenter(calls):
    def handler(key):
        def run(**kwargs):
            calls.append((key, kwargs))
            return SimpleNamespace(success=True, message="ok", error_code=None, data={})
        return run

    session = SimpleNamespace(user_id="u", active_branch_id="b")
    return SalesPosPresenter(session_context=session, command_handlers={
        key: handler(key) for key in ("record_payment", "begin_checkout", "start_sale",
                                      "open_sale")})


def test_the_presenter_forwards_the_caller_s_operation_id():
    calls = []
    presenter = _presenter(calls)
    op = presenter.new_operation_id()

    presenter.record_payment(sale_id="s", method="CASH", amount=Decimal("1"), operation_id=op)
    presenter.record_payment(sale_id="s", method="CASH", amount=Decimal("1"), operation_id=op)
    presenter.begin_checkout(sale_id="s", operation_id=op)
    presenter.open_sale(operation_id=op)
    presenter.start_sale(operation_id=op)

    assert [kwargs["operation_id"] for _key, kwargs in calls] == [op] * 5


def test_without_an_operation_id_each_call_gets_a_new_uuidv7():
    calls = []
    presenter = _presenter(calls)

    presenter.record_payment(sale_id="s", method="CASH", amount=Decimal("1"))
    presenter.record_payment(sale_id="s", method="CASH", amount=Decimal("1"))

    first, second = (kwargs["operation_id"] for _key, kwargs in calls)
    assert first != second
    validate_uuidv7(first)
    validate_uuidv7(second)
    assert presenter.new_operation_id() != presenter.new_operation_id()


# ── diálogo de cobro ─────────────────────────────────────────────────────

class _Presenter:
    """Doble del presentador: `record_payment` puede fallar con una excepción
    DESPUÉS de haberse aplicado (la respuesta se pierde)."""

    def __init__(self, *, lose_first_payment_response=False):
        self.calls = []
        self._lose = lose_first_payment_response
        self._lose_checkout = False
        self._issued = 0

    def new_operation_id(self):
        from backend.shared.ids import new_uuid
        self._issued += 1
        return new_uuid()

    def payment_methods(self, *, has_customer=False):
        return ("CASH", "CARD")

    def cash_tender(self, **kw):
        return None

    def payment_amount_problem(self, **kw):
        return None

    def payment_reference_problem(self, **kw):
        return None

    def begin_checkout(self, **kw):
        self.calls.append(("begin", kw))
        return SimpleNamespace(success=True, message="ok", error_code=None, data={})

    def record_payment(self, **kw):
        self.calls.append(("pago", kw))
        if self._lose:
            self._lose = False
            raise TimeoutError("la respuesta no llegó")
        return SimpleNamespace(success=True, message="ok", error_code=None, data={})

    def checkout_sale(self, **kw):
        self.calls.append(("cobrar", kw))
        if self._lose_checkout:
            self._lose_checkout = False
            raise TimeoutError("la respuesta del cobro no llegó")
        return SimpleNamespace(success=True, message="ok", error_code=None, data={})


def _dialog(presenter):
    from frontend.desktop.modules.sales_pos.dialogs.payment_dialog import PaymentDialog
    dialog = PaymentDialog(presenter, sale_id="v1", total_due=Decimal("100"))
    for method, amount in (("CARD", "40"), ("CASH", "60")):
        dialog.select_method(method)
        dialog.set_amount(Decimal(amount))
        dialog._add_line()
    return dialog


def _ops(presenter, step):
    return [kw["operation_id"] for name, kw in presenter.calls if name == step]


def test_a_retry_after_a_lost_response_resends_the_same_operation_ids(app):
    presenter = _Presenter(lose_first_payment_response=True)
    dialog = _dialog(presenter)

    with pytest.raises(TimeoutError):
        dialog._confirm()
    dialog._confirm()

    pagos = _ops(presenter, "pago")
    # 1.ª: tarjeta (respuesta perdida); 2.ª: tarjeta otra vez con LA MISMA clave; 3.ª: efectivo.
    assert len(pagos) == 3
    assert pagos[0] == pagos[1]
    assert pagos[2] != pagos[0]
    assert len(set(_ops(presenter, "begin"))) == 1
    assert dialog.completed is True


def test_each_payment_line_has_its_own_operation_id(app):
    presenter = _Presenter()
    dialog = _dialog(presenter)

    dialog._confirm()

    pagos = _ops(presenter, "pago")
    assert len(pagos) == 2 and len(set(pagos)) == 2
    for op in pagos + _ops(presenter, "begin"):
        validate_uuidv7(op)


def test_a_checkout_retry_resends_the_same_operation_id(app):
    """SDLC-ARQ-IDEM-002: si la respuesta del cobro se pierde, el reintento
    lleva la misma clave y el backend devuelve el cobro ya aplicado."""
    presenter = _Presenter()
    presenter._lose_checkout = True
    dialog = _dialog(presenter)

    with pytest.raises(TimeoutError):
        dialog._confirm()
    dialog._confirm()

    cobros = _ops(presenter, "cobrar")
    assert len(cobros) == 2 and cobros[0] == cobros[1]
    validate_uuidv7(cobros[0])
    assert len(_ops(presenter, "pago")) == 2      # los pagos no se repiten


def test_a_returned_checkout_failure_gets_a_new_operation_id_next_time(app, monkeypatch):
    """Un fallo DEVUELTO no se registró: el siguiente intento lleva clave nueva
    (sólo la respuesta perdida reutiliza la clave)."""
    from frontend.desktop.components.dialogs import MessageDialog
    monkeypatch.setattr(MessageDialog, "warning", staticmethod(lambda *a, **k: None))
    presenter = _Presenter()
    results = iter([SimpleNamespace(success=False, message="caja", error_code="X", data={}),
                    SimpleNamespace(success=True, message="ok", error_code=None, data={})])
    original = presenter.checkout_sale

    def checkout(**kw):
        original(**kw)
        return next(results)

    presenter.checkout_sale = checkout
    dialog = _dialog(presenter)

    dialog._confirm()
    dialog._confirm()

    cobros = _ops(presenter, "cobrar")
    assert len(cobros) == 2 and cobros[0] != cobros[1]


# ── devolución y reverso (SDLC-ARQ-IDEM-002) ─────────────────────────────

class _ReturnPresenter:
    def __init__(self):
        self.calls, self._lose = [], True

    def recent_posted_sales(self):
        return []

    def new_operation_id(self):
        from backend.shared.ids import new_uuid
        return new_uuid()

    def _answer(self, name, kw):
        self.calls.append((name, kw))
        if self._lose:
            self._lose = False
            raise TimeoutError("la respuesta no llegó")
        return SimpleNamespace(success=True, message="ok", error_code=None, data={})

    def return_line(self, **kw):
        return self._answer("devolver", kw)

    def reverse_sale(self, **kw):
        return self._answer("reversar", kw)


def _return_dialog(presenter):
    from frontend.desktop.modules.sales_pos.dialogs.return_sale_dialog import ReturnSaleDialog
    dialog = ReturnSaleDialog(presenter, can_reverse=True)
    dialog._sale = SimpleNamespace(id="v1")
    dialog._lines_table.selected_row_id = lambda: "l1"
    dialog._quantity.decimal_value = lambda: Decimal("1")
    dialog._reason.value = lambda: "motivo"
    dialog._authorize = lambda: ("gerente", "")
    dialog._after = lambda *a, **k: None
    return dialog


@pytest.mark.parametrize("action, step", [("_return_line", "devolver"), ("_reverse", "reversar")])
def test_a_lost_return_response_is_retried_with_the_same_key(app, action, step):
    presenter = _ReturnPresenter()
    dialog = _return_dialog(presenter)

    with pytest.raises(TimeoutError):
        getattr(dialog, action)()
    getattr(dialog, action)()          # reintento: la misma intención
    getattr(dialog, action)()          # respuesta recibida: intención nueva

    ops = _ops(presenter, step)
    assert len(ops) == 3 and ops[0] == ops[1] and ops[2] != ops[1]
    validate_uuidv7(ops[0])
