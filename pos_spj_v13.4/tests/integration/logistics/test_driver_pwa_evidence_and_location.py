"""SDLC-ORD-007 — evidencia de entrega y ubicación en ruta desde la PWA del repartidor.

Decisiones del responsable (2026-11-02):
- Evidencia: PIN de 4 dígitos si el monto del pedido es mayor a 500, valor
  configurable (por sucursal, en Pedidos → Configuración).
- Ubicación: se rastrea al repartidor durante toda la ruta.

Antes de este cambio la API no tenía ruta de ubicación, el PIN era un booleano que
mandaba el teléfono (siempre `false`) y ninguna entrega podía exigirlo.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.application.orders_delivery.use_cases.delivery_job_use_cases import (
    CreateDeliveryJobUseCase,
)
from backend.application.orders_delivery.use_cases.delivery_settings_use_cases import (
    SetDeliveryPinThresholdUseCase,
)
from backend.application.orders_delivery.use_cases.driver_use_cases import (
    ProposeAssignmentUseCase,
    RegisterDriverProfileUseCase,
)
from backend.application.orders_delivery.use_cases.inventory_use_cases import (
    ReserveOrderInventoryUseCase,
)
from backend.application.orders_delivery.use_cases.order_capture_use_cases import (
    ConfirmCustomerOrderUseCase,
    CreateCustomerOrderUseCase,
)
from backend.application.orders_delivery.use_cases.preparation_use_cases import (
    AssignPreparationUseCase,
    CompletePreparationUseCase,
    RecordPreparedLineUseCase,
    StartPreparationUseCase,
)
from backend.infrastructure.db.repositories.orders_delivery.customer_order_repository import (
    CustomerOrderRepository,
)
from backend.infrastructure.db.schema.whatsapp_schema import create_whatsapp_schema
from backend.shared.ids import new_uuid
from tests.integration._delivery_address import give_delivery_address
from tests.integration.logistics.test_driver_pwa_api import (  # noqa: F401 - fixture conn
    _allow_all,
    _client,
    _command,
    _login,
    _seed_balance,
    conn,
)


@pytest.fixture
def db(conn):
    create_whatsapp_schema(conn)
    return conn


def _accepted_job(conn, api, headers, *, branch_id, driver_id, unit_price: str,
                  phone: str | None = "+525512345678") -> str:
    product_id = new_uuid()
    _seed_balance(conn, product_id=product_id, branch_id=branch_id)
    order_id = CreateCustomerOrderUseCase(_allow_all()).execute(
        conn, branch_id=branch_id, channel="POS", order_type="STANDARD",
        fulfillment_type="HOME_DELIVERY", contact_phone=phone,
        lines=[{"product_id": product_id, "unit_price": unit_price, "requested_quantity": "1"}],
        actor_user_id=new_uuid(), operation_id=new_uuid()).entity_id
    give_delivery_address(conn, order_id, branch_id=branch_id, authorization=_allow_all())
    for uc in (ConfirmCustomerOrderUseCase, ReserveOrderInventoryUseCase):
        uc(_allow_all()).execute(conn, order_id=order_id, actor_user_id=new_uuid(),
                                 operation_id=new_uuid())
    AssignPreparationUseCase(_allow_all()).execute(
        conn, order_id=order_id, assigned_to_user_id=new_uuid(),
        actor_user_id=new_uuid(), operation_id=new_uuid())
    StartPreparationUseCase(_allow_all()).execute(
        conn, order_id=order_id, actor_user_id=new_uuid(), operation_id=new_uuid())
    line_id = CustomerOrderRepository(conn).get(order_id).lines[0].id
    RecordPreparedLineUseCase(_allow_all()).execute(
        conn, order_id=order_id, line_id=line_id, quantity="1",
        actor_user_id=new_uuid(), operation_id=new_uuid())
    CompletePreparationUseCase(_allow_all()).execute(
        conn, order_id=order_id, actor_user_id=new_uuid(), operation_id=new_uuid())
    job_id = CreateDeliveryJobUseCase(_allow_all()).execute(
        conn, order_id=order_id, branch_id=branch_id, actor_user_id=new_uuid(),
        operation_id=new_uuid(), cash_to_collect=Decimal(unit_price),
        payment_method_expected="CASH").entity_id
    RegisterDriverProfileUseCase(_allow_all()).execute(
        conn, driver_id=driver_id, branch_id=branch_id, actor_user_id=new_uuid(),
        operation_id=new_uuid())
    assignment_id = ProposeAssignmentUseCase(_allow_all()).execute(
        conn, delivery_job_id=job_id, driver_id=driver_id, actor_user_id=new_uuid(),
        operation_id=new_uuid()).entity_id
    _post(api, headers, f"/api/delivery/mobile/assignments/{assignment_id}/accept")
    return job_id


def _post(api, headers, path, **body):
    op = new_uuid()
    return api.post(path, json=_command(headers, op, **body),
                    headers={**headers, "Idempotency-Key": op})


def _to_arrived(api, headers, job_id):
    for action in ("dispatch", "depart", "arrive"):
        response = _post(api, headers, f"/api/delivery/mobile/jobs/{job_id}/{action}")
        assert response.status_code == 200, response.text


def _attempt(api, headers, job_id, **extra):
    body = dict(successful=True, recipientName="Juan Pérez", latitude=19.43,
                longitude=-99.13, failureReason=None)
    body.update(extra)
    return _post(api, headers, f"/api/delivery/mobile/jobs/{job_id}/attempts", **body)


def _pin_from_notice(conn) -> str:
    bodies = [json.loads(r[0])["body"] for r in conn.execute(
        "SELECT payload_json FROM whatsapp_outbox ORDER BY created_at").fetchall()]
    with_pin = [b for b in bodies if "código de entrega" in b]
    assert with_pin, bodies
    return next(tok for tok in with_pin[-1].replace(".", " ").split() if tok.isdigit()
                and len(tok) == 4)


def _job_view(api, headers, job_id):
    jobs = api.get("/api/delivery/mobile/jobs", headers=headers).json()["jobs"]
    return next(job for job in jobs if job["deliveryJobId"] == job_id)


class TestDeliveryPin:
    def test_order_above_threshold_requires_the_pin_sent_to_the_customer(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        job_id = _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                               unit_price="600.00")
        _to_arrived(api, headers, job_id)

        assert _job_view(api, headers, job_id)["pinRequired"] is True
        pin = _pin_from_notice(db)
        row = db.execute("SELECT delivery_pin_hash FROM delivery_jobs WHERE id=?",
                         (job_id,)).fetchone()
        assert row[0] and pin not in row[0]  # se guarda el hash, nunca el PIN

        sin_pin = _attempt(api, headers, job_id)
        assert sin_pin.status_code == 409
        assert sin_pin.json()["detail"]["code"] == "DELIVERY_PIN_REQUIRED"

        otro = "0000" if pin != "0000" else "1111"
        equivocado = _attempt(api, headers, job_id, deliveryPin=otro)
        assert equivocado.json()["detail"]["code"] == "DELIVERY_PIN_INVALID"

        # Un `pinVerified=true` del teléfono no sustituye al PIN.
        mentira = _attempt(api, headers, job_id, pinVerified=True)
        assert mentira.json()["detail"]["code"] == "DELIVERY_PIN_REQUIRED"

        correcto = _attempt(api, headers, job_id, deliveryPin=pin)
        assert correcto.status_code == 200, correcto.text
        intento = db.execute(
            "SELECT pin_verified, latitude, longitude FROM delivery_attempts"
            " WHERE delivery_job_id=?", (job_id,)).fetchone()
        assert intento == (1, 19.43, -99.13)

    def test_order_at_or_below_threshold_needs_no_pin_and_keeps_the_location(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        job_id = _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                               unit_price="500.00")
        _to_arrived(api, headers, job_id)
        assert _job_view(api, headers, job_id)["pinRequired"] is False

        response = _attempt(api, headers, job_id, pinVerified=True)
        assert response.status_code == 200, response.text
        intento = db.execute(
            "SELECT pin_verified, latitude, longitude FROM delivery_attempts"
            " WHERE delivery_job_id=?", (job_id,)).fetchone()
        # Sin PIN emitido no hay nada que verificar: el booleano del teléfono no cuenta.
        assert intento == (0, 19.43, -99.13)

    def test_threshold_is_configurable_per_branch(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        result = SetDeliveryPinThresholdUseCase(_allow_all()).execute(
            db, branch_id=branch_id, amount="5.00", actor_user_id=new_uuid(),
            operation_id=new_uuid())
        assert result.success, result.message
        job_id = _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                               unit_price="10.00")
        _to_arrived(api, headers, job_id)
        assert _job_view(api, headers, job_id)["pinRequired"] is True

    def test_threshold_rejects_negative_or_non_numeric_amounts(self, db):
        for amount in ("-1", "abc", ""):
            result = SetDeliveryPinThresholdUseCase(_allow_all()).execute(
                db, branch_id=new_uuid(), amount=amount, actor_user_id=new_uuid(),
                operation_id=new_uuid())
            assert not result.success


class TestDriverLocation:
    def _ping(self, api, headers, **extra):
        body = dict(latitude=19.4326, longitude=-99.1332, accuracyMeters=12)
        body.update(extra)
        return _post(api, headers, "/api/delivery/mobile/locations", **body)

    def test_records_location_while_on_route_and_is_idempotent(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        job_id = _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                               unit_price="10.00")
        _post(api, headers, f"/api/delivery/mobile/jobs/{job_id}/dispatch")

        op = new_uuid()
        body = _command(headers, op, latitude=19.4326, longitude=-99.1332, accuracyMeters=12)
        first = api.post("/api/delivery/mobile/locations", json=body,
                         headers={**headers, "Idempotency-Key": op})
        again = api.post("/api/delivery/mobile/locations", json=body,
                         headers={**headers, "Idempotency-Key": op})
        assert first.status_code == 200, first.text
        assert again.status_code == 200
        rows = db.execute(
            "SELECT driver_id, branch_id, latitude, longitude, accuracy_meters"
            " FROM delivery_driver_locations").fetchall()
        assert rows == [(driver_id, branch_id, 19.4326, -99.1332, 12)]

    def test_rejects_location_when_driver_is_not_on_route(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                      unit_price="10.00")  # aceptado, sin despachar
        response = self._ping(api, headers)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "DRIVER_NOT_ON_ROUTE"
        assert db.execute("SELECT COUNT(*) FROM delivery_driver_locations").fetchone()[0] == 0

    def test_rejects_impossible_coordinates(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        job_id = _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                               unit_price="10.00")
        _post(api, headers, f"/api/delivery/mobile/jobs/{job_id}/dispatch")
        response = self._ping(api, headers, latitude=123.0)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "INVALID_DRIVER_LOCATION"

    def test_old_points_are_purged_after_the_retention_window(self, db):
        api, driver_id, branch_id = _client(db)
        headers = _login(api)
        job_id = _accepted_job(db, api, headers, branch_id=branch_id, driver_id=driver_id,
                               unit_price="10.00")
        _post(api, headers, f"/api/delivery/mobile/jobs/{job_id}/dispatch")
        viejo = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="seconds")
        db.execute(
            "INSERT INTO delivery_driver_locations (id, driver_id, branch_id, latitude,"
            " longitude, accuracy_meters, captured_at, received_at, operation_id)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (new_uuid(), driver_id, branch_id, 1.0, 1.0, None, viejo, viejo, new_uuid()))
        assert self._ping(api, headers).status_code == 200
        latitudes = [r[0] for r in db.execute(
            "SELECT latitude FROM delivery_driver_locations").fetchall()]
        assert latitudes == [19.4326]
