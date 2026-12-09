"""SDLC-SALES-004 — expiración de ventas suspendidas: por venta, en nombre de
quien la suspendió, con el sobre completo de la cancelación y programada
(ciclo periódico a las 8 h y al cerrar la caja del cajero).

Decisión del responsable (BACKLOG 2026-11-02): «¿Vigencia de una venta
suspendida? → al cerrar caja u 8 h».
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backend.application.inventory.authorization import InventoryAuthorizationPolicy
from backend.application.sales.use_cases.suspension_sweep_use_cases import (
    DEFAULT_MAX_AGE_HOURS,
    ExpireSuspendedSalesUseCase,
)
from backend.domain.sales.enums import SaleStatus
from backend.infrastructure.db.repositories.sales.sale_repository import SaleRepository
from tests.unit._canonical_stock import allow_all_inventory
from tests.unit.test_sales_suspension import (  # noqa: F401 - fixture
    _backdate_suspension,
    _suspend_a_sale,
    conn,
)


class _DenyFirstRelease:
    """Niega la PRIMERA liberación de reserva y concede todo lo demás: simula
    una venta cuyo inventario no se puede soltar en esta pasada."""

    def __init__(self) -> None:
        self.denied = 0

    def has_permission(self, user_id: str, permission_code: str) -> bool:
        if permission_code.endswith("reserva.liberar") or "RELEASE" in permission_code.upper():
            if self.denied == 0:
                self.denied += 1
                return False
        return True


def _status(conn, sale_id):
    return SaleRepository(conn).get(sale_id).status


def _cancelled_payload(conn, sale_id) -> dict:
    row = conn.execute(
        "SELECT payload_json FROM sales_outbox WHERE event_name='SALE_CANCELLED'"
        " AND payload_json LIKE ?", (f'%"entity_id": "{sale_id}"%',)).fetchone()
    assert row is not None
    return json.loads(row["payload_json"])


def test_una_venta_que_falla_no_aborta_las_demas(conn):
    sale_a, _c1, _b1 = _suspend_a_sale(conn)
    sale_b, _c2, _b2 = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_a, hours_ago=12)   # la más vieja: se barre primero
    _backdate_suspension(conn, sale_b, hours_ago=10)
    checker = _DenyFirstRelease()

    result = ExpireSuspendedSalesUseCase(
        inventory_authorization=InventoryAuthorizationPolicy(checker),
    ).sweep(conn, max_age_hours=4)

    assert checker.denied == 1
    assert _status(conn, sale_a) is SaleStatus.SUSPENDED
    assert SaleRepository(conn).get(sale_a).inventory_reservation_id is not None
    assert _status(conn, sale_b) is SaleStatus.CANCELLED
    assert result.expired_sale_ids == (sale_b,)
    assert [f.sale_id for f in result.failures] == [sale_a]
    # Compatibilidad: `execute` sigue devolviendo cuántas expiró.
    assert ExpireSuspendedSalesUseCase(
        inventory_authorization=allow_all_inventory()).execute(conn, max_age_hours=4) == 1
    assert _status(conn, sale_a) is SaleStatus.CANCELLED


def test_sin_politica_inyectada_libera_en_nombre_de_quien_suspendio(conn):
    """El barrido no inventa un usuario «sistema»: Inventario concede a la
    expiración sólo liberar la reserva, en nombre de quien suspendió."""
    sale_id, cashier, _branch = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_id, hours_ago=10)

    result = ExpireSuspendedSalesUseCase().sweep(conn, max_age_hours=4)

    assert result.failures == ()
    assert _status(conn, sale_id) is SaleStatus.CANCELLED
    estados = {row["status"] for row in conn.execute(
        "SELECT status FROM inventory_reservation WHERE source_document_id=?", (sale_id,))}
    assert estados and "ACTIVE" not in estados
    payload = _cancelled_payload(conn, sale_id)
    assert payload.get("user_id") == cashier or payload.get("actor_user_id") == cashier


def test_el_evento_de_cancelacion_lleva_cliente_y_canje(conn):
    """Fidelidad devuelve el canje con `customer_id` y `loyalty_redeemed`, igual
    que en una cancelación manual."""
    sale_id, _cashier, _branch = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_id, hours_ago=10)

    ExpireSuspendedSalesUseCase(inventory_authorization=allow_all_inventory()).execute(
        conn, max_age_hours=4)

    data = _cancelled_payload(conn, sale_id)
    inner = data.get("payload") if isinstance(data.get("payload"), dict) else data
    assert "customer_id" in inner
    assert "loyalty_redeemed" in inner
    assert inner.get("expired") is True


def test_la_vigencia_por_omision_es_de_8_horas(conn):
    vieja, _c1, _b1 = _suspend_a_sale(conn)
    reciente, _c2, _b2 = _suspend_a_sale(conn)
    _backdate_suspension(conn, vieja, hours_ago=8.5)
    _backdate_suspension(conn, reciente, hours_ago=7.5)

    assert DEFAULT_MAX_AGE_HOURS == 8
    expired = ExpireSuspendedSalesUseCase(
        inventory_authorization=allow_all_inventory()).execute(conn)

    assert expired == 1
    assert _status(conn, vieja) is SaleStatus.CANCELLED
    assert _status(conn, reciente) is SaleStatus.SUSPENDED


def test_al_cerrar_caja_expiran_las_suspendidas_de_ese_cajero(conn):
    from backend.application.sales.integrations.wiring import on_cash_shift_closed

    mia, cashier, branch = _suspend_a_sale(conn)
    otra, _otro_cajero, _otra_sucursal = _suspend_a_sale(conn)
    closed_at = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(
        timespec="seconds")

    expired = on_cash_shift_closed(conn, {
        "event_id": "e", "operation_id": "o", "entity_id": "turno",
        "payload": {"branch_id": branch, "cashier_user_id": cashier,
                    "closed_at": closed_at}})

    assert expired == 1
    assert _status(conn, mia) is SaleStatus.CANCELLED
    assert _status(conn, otra) is SaleStatus.SUSPENDED


def test_el_ciclo_periodico_barre_las_suspendidas_antes_de_despachar(conn, monkeypatch):
    import backend.application.loyalty.integrations.finance_posting as finance_posting
    import backend.application.sales.integrations.wiring as sales_wiring
    from backend.bootstrap.wiring import event_wiring

    orden: list[str] = []
    monkeypatch.setattr(finance_posting, "post_loyalty_finance", lambda c: None)
    monkeypatch.setattr(event_wiring, "_expire_coupons", lambda c: 0)

    def _dispatch(c, bus):
        orden.append("dispatch")
        return {}
    monkeypatch.setattr(sales_wiring, "dispatch_sales_outbox", _dispatch)

    sale_id, _cashier, _branch = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_id, hours_ago=9)

    result = event_wiring.loyalty_sales_tick(conn, None)

    assert result.get("suspended_sales_expired") == 1
    assert _status(conn, sale_id) is SaleStatus.CANCELLED
    assert orden == ["dispatch"]


def test_la_venta_recargada_de_otra_sucursal_no_se_expira(conn):
    """Integración ronda 4: el barrido no pasa por `_load_sale` (no tiene
    sesión); su alcance es la sucursal a la que se acotó. Una venta recargada
    que no es de esa sucursal no se toca."""
    sale_id, _cashier, branch = _suspend_a_sale(conn)
    _backdate_suspension(conn, sale_id, hours_ago=10)
    use_case = ExpireSuspendedSalesUseCase(inventory_authorization=allow_all_inventory())

    assert use_case._expire_one(conn, sale_id, reason="x",
                                expected_branch_id=f"otra-{branch}") is False
    assert _status(conn, sale_id) is SaleStatus.SUSPENDED

    assert use_case._expire_one(conn, sale_id, reason="x", expected_branch_id=branch) is True
    assert _status(conn, sale_id) is SaleStatus.CANCELLED
