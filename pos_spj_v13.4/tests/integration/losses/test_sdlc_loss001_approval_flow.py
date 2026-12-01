"""SDLC-LOSS-001 — una merma enviada se puede aprobar: con ``MERMA.aprobar``,
quien la reportó no la aprueba, por encima del umbral (5 % del stock por
omisión, ajustable) se exige ``MERMA.aprobar_sobre_limite``, y aprobar descarga
el inventario UNA vez y pide el asiento UNA vez (reintentar no duplica).

Antes: ``LossCase.approve()`` no tenía llamador y nada llegaba a APPROVED, así
que una merma nunca bajaba stock ni llegaba al mayor.
"""
from __future__ import annotations

import importlib
import json
import sqlite3
from datetime import date
from decimal import Decimal

import pytest

from backend.application.finance.wiring import finance_periodic_tick, wire_finance
from backend.application.inventory.permissions import InventoryPermissions
from backend.application.inventory.use_cases import (
    PostInventoryMovementUseCase,
    ReverseInventoryMovementUseCase,
)
from backend.application.losses.approval import ApproveLossCommand, LossApprovalService
from backend.application.losses.execution_context import LossExecutionContext
from backend.application.losses.loss_inventory_integration import LossInventoryIntegrationService
from backend.application.losses.permissions import LossPermissions as P
from backend.application.losses.valuation import LossValuationService
from backend.application.services.finance.finance_bootstrap import bootstrap_finance
from backend.domain.finance.enums import PostingPurpose
from backend.domain.inventory.entities.inventory_movement import (
    InventoryMovement,
    InventoryMovementLine,
)
from backend.domain.inventory.enums import MovementType
from backend.domain.losses.exceptions import (
    LossPermissionDeniedError,
    LossSegregationOfDutiesError,
)
from backend.infrastructure.db.repositories.finance.unit_of_work import FinanceUnitOfWork
from backend.infrastructure.db.schema.finance_schema import create_finance_schema
from backend.infrastructure.db.schema.inventory_schema import create_inventory_schema
from backend.infrastructure.integrations.losses_inventory_gateway import LossesInventoryGateway
from backend.infrastructure.persistence.loss_approval_repository import LossApprovalRepository
from backend.infrastructure.persistence.loss_inventory_repository import LossInventoryRepository
from backend.infrastructure.persistence.loss_valuation_repository import LossValuationRepository
from backend.shared.events.application_bus import ApplicationEventBus
from backend.shared.ids import new_uuid

BASE = (P.APPROVE, P.POST_INVENTORY, P.VALUE_LOSS)


class _Auth:
    def __init__(self, grants: dict[str, set[str]]) -> None:
        self.grants = grants

    def require(self, user_id, code):
        if code not in self.grants.get(user_id, set()):
            raise LossPermissionDeniedError(f"{user_id} sin {code}")


class _Costos:
    def __init__(self, _conn) -> None:
        pass

    def unit_cost(self, _product_id, _branch_id=None):
        return Decimal("50")


@pytest.fixture
def env():
    db = sqlite3.connect(":memory:")
    create_finance_schema(db)
    bootstrap_finance(db, today=date.today())
    create_inventory_schema(db)
    importlib.import_module("migrations.standalone.174_losses_bounded_context_schema").run(db)
    e = {"db": db, "reporter": new_uuid(), "approver": new_uuid(), "branch": new_uuid(),
         "warehouse": new_uuid(), "product": new_uuid(), "location": new_uuid()}
    db.execute("INSERT INTO storage_locations (id,warehouse_id,code,name,location_type,status)"
               " VALUES (?,?,'AVAILABLE','Disponible','AVAILABLE','ACTIVE')",
               (e["location"], e["warehouse"]))
    receipt = InventoryMovement.create(
        movement_type=MovementType.PURCHASE_RECEIPT, branch_id=e["branch"],
        warehouse_id=e["warehouse"], source_module="test", source_document_type="SEED",
        source_document_id=new_uuid(), operation_id=new_uuid(),
        created_by_user_id=e["reporter"], lines=[InventoryMovementLine.create(
            product_id=e["product"], quantity=Decimal("10"), to_location_id=e["location"])])
    assert PostInventoryMovementUseCase().execute(db, receipt, actor_user_id="u").success
    db.commit()
    yield e
    db.close()


def _case(e, quantity: str) -> str:
    db = e["db"]
    classification, reason = db.execute(
        "SELECT c.id,r.id FROM loss_classifications c JOIN loss_reasons r"
        " ON r.classification_id=c.id WHERE c.code='HANDLING_DAMAGE'").fetchone()
    case_id, now = new_uuid(), "2026-08-03T00:00:00+00:00"
    db.execute(
        "INSERT INTO loss_cases (id,operation_id,branch_id,warehouse_id,reported_by_user_id,"
        "classification_id,reason_id,origin,status,requires_inventory_posting,occurred_at,"
        "submitted_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,'INVENTORY','SUBMITTED',1,"
        "?,?,?,?)", (case_id, new_uuid(), e["branch"], e["warehouse"], e["reporter"],
                     classification, reason, now, now, now, now))
    db.execute(
        "INSERT INTO loss_lines (id,loss_case_id,product_id,quantity,weight,unit,unit_cost,"
        "gross_value,recoverable_value,net_loss_value,created_at)"
        " VALUES (?,?,?,?,'0','PZA','0','0','0','0',?)",
        (new_uuid(), case_id, e["product"], quantity, now))
    db.commit()
    return case_id


def _service(e, grants, threshold="5"):
    db, auth = e["db"], _Auth(grants)
    gateway = LossesInventoryGateway(db, PostInventoryMovementUseCase(),
                                     ReverseInventoryMovementUseCase())
    return LossApprovalService(
        LossApprovalRepository(db), auth,
        inventory=LossInventoryIntegrationService(LossInventoryRepository(db), gateway, auth),
        valuation=LossValuationService(LossValuationRepository(db), auth),
        cost_reader_factory=_Costos, threshold_reader=lambda _branch: Decimal(threshold))


def _ctx(e, actor):
    return LossExecutionContext(actor, e["branch"], frozenset({e["branch"]}),
                                frozenset({e["warehouse"]}),
                                frozenset({InventoryPermissions.VIEW_OWN_BRANCH}))


def _stock(e):
    return Decimal(e["db"].execute(
        "SELECT quantity FROM inventory_balances WHERE product_id=?",
        (e["product"],)).fetchone()[0])


def _recognitions(e):
    return [json.loads(r[0]) for r in e["db"].execute(
        "SELECT payload_json FROM loss_outbox"
        " WHERE event_name='LOSS_FINANCE_RECOGNITION_REQUESTED'")]


def test_aprobar_descarga_inventario_y_asienta_una_vez(env):
    case = _case(env, "0.4")  # 4 % del stock: dentro del umbral
    svc = _service(env, {env["approver"]: set(BASE)})
    op = new_uuid()
    r = svc.approve(ApproveLossCommand(op, case, _ctx(env, env["approver"]), "Daño visible"))
    replay = svc.approve(ApproveLossCommand(op, case, _ctx(env, env["approver"]), "Daño visible"))

    assert r.status == "INVENTORY_POSTED" and replay.replayed
    assert _stock(env) == Decimal("9.6")
    (pedido,) = _recognitions(env)
    assert Decimal(pedido["amount"]) == Decimal("20.0")

    bus = ApplicationEventBus()
    wire_finance(bus, env["db"])
    finance_periodic_tick(env["db"], bus, today=date.today())
    finance_periodic_tick(env["db"], bus, today=date.today())
    with FinanceUnitOfWork(env["db"]) as uow:
        entry = uow.journal_entries.find_by_posting_reference(
            "losses", pedido["entity_id"], PostingPurpose.WASTE)
    assert entry is not None and entry.total_debits().to_string() == "20.00"
    assert env["db"].execute("SELECT COUNT(*) FROM journal_entries"
                             " WHERE source_module='losses'").fetchone()[0] == 1


def test_quien_reporta_no_aprueba(env):
    case = _case(env, "0.4")
    svc = _service(env, {env["reporter"]: set(BASE)})
    with pytest.raises(LossSegregationOfDutiesError):
        svc.approve(ApproveLossCommand(new_uuid(), case, _ctx(env, env["reporter"]), "x"))
    assert _stock(env) == Decimal("10")


def test_sobre_el_umbral_exige_permiso_de_gerente(env):
    case = _case(env, "2")  # 20 % del stock
    svc = _service(env, {env["approver"]: set(BASE)})
    with pytest.raises(LossPermissionDeniedError):
        svc.approve(ApproveLossCommand(new_uuid(), case, _ctx(env, env["approver"]), "x"))
    assert _stock(env) == Decimal("10")
    assert env["db"].execute("SELECT status FROM loss_cases WHERE id=?",
                             (case,)).fetchone()[0] == "SUBMITTED"

    gerente = _service(env, {env["approver"]: {*BASE, P.APPROVE_OVER_LIMIT}})
    r = gerente.approve(ApproveLossCommand(new_uuid(), case, _ctx(env, env["approver"]), "x"))
    assert r.status == "INVENTORY_POSTED" and _stock(env) == Decimal("8")
    permiso, = env["db"].execute("SELECT permission_code FROM loss_approvals"
                                 " WHERE loss_case_id=?", (case,)).fetchone()
    assert permiso == P.APPROVE_OVER_LIMIT


def test_el_umbral_es_ajustable(env):
    case = _case(env, "2")
    svc = _service(env, {env["approver"]: set(BASE)}, threshold="25")
    r = svc.approve(ApproveLossCommand(new_uuid(), case, _ctx(env, env["approver"]), "x"))
    assert r.status == "INVENTORY_POSTED"


def test_rechazar_no_mueve_inventario(env):
    case = _case(env, "0.4")
    svc = _service(env, {env["approver"]: {P.REJECT}})
    svc.reject(ApproveLossCommand(new_uuid(), case, _ctx(env, env["approver"]), "No procede"))
    assert env["db"].execute("SELECT status FROM loss_cases WHERE id=?",
                             (case,)).fetchone()[0] == "REJECTED"
    assert _stock(env) == Decimal("10")


def test_pendientes_lista_lo_enviado_de_la_sucursal(env):
    env["db"].execute("CREATE TABLE IF NOT EXISTS products (id TEXT PRIMARY KEY, name TEXT)")
    env["db"].execute("INSERT INTO products VALUES (?, 'Pechuga')", (env["product"],))
    case = _case(env, "0.4")
    svc = _service(env, {env["approver"]: {P.PENDING_VIEW}})
    (fila,) = svc.pending(_ctx(env, env["approver"]))
    assert fila["id"] == case and "Pechuga 0.4 PZA" in fila["lines"]
