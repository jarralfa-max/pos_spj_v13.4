"""SDLC-LOSS-001 (lado Mermas) — la revaluación dice a Finanzas qué valuación
reemplaza, y el reverso de inventario dice qué valuación revertir."""
from __future__ import annotations

import importlib
import json
import sqlite3
from decimal import Decimal

from backend.application.losses.execution_context import LossExecutionContext
from backend.application.losses.outbox_dispatcher import REQUIRES_CONSUMER
from backend.application.losses.valuation import (
    LossValuationService,
    ValuationLineInput,
    ValueLossCaseCommand,
)
from backend.domain.losses.valuation import CostBasis, CostReferenceType
from backend.infrastructure.persistence.loss_inventory_repository import LossInventoryRepository
from backend.infrastructure.persistence.loss_valuation_repository import LossValuationRepository
from backend.shared.ids import new_uuid


class _Auth:
    def require(self, *_):
        pass


def _db():
    db = sqlite3.connect(":memory:")
    importlib.import_module("migrations.standalone.174_losses_bounded_context_schema").run(db)
    case, branch, warehouse, actor, line = (new_uuid() for _ in range(5))
    classification, reason = db.execute(
        "SELECT classification_id,id FROM loss_reasons LIMIT 1").fetchone()
    now = "2026-08-04T10:00:00+00:00"
    db.execute(
        "INSERT INTO loss_cases (id,operation_id,branch_id,warehouse_id,reported_by_user_id,"
        "classification_id,reason_id,origin,status,requires_inventory_posting,occurred_at,"
        "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (case, new_uuid(), branch, warehouse, actor, classification, reason, "INVENTORY",
         "INVENTORY_POSTED", 0, now, now, now))
    db.execute(
        "INSERT INTO loss_lines (id,loss_case_id,product_id,quantity,weight,unit,unit_cost,"
        "gross_value,recoverable_value,net_loss_value,created_at)"
        " VALUES (?,?,?,'3','0','unit','0','0','0','0',?)", (line, case, new_uuid(), now))
    return db, case, branch, warehouse, actor, line


def _value(db, case, branch, warehouse, actor, line, unit_cost):
    svc = LossValuationService(LossValuationRepository(db), _Auth())
    ctx = LossExecutionContext(actor, branch, frozenset(), frozenset({warehouse}))
    return svc.value(ValueLossCaseCommand(new_uuid(), case, ctx, "MXN", (ValuationLineInput(
        line, CostReferenceType.INVENTORY_AVERAGE, new_uuid(), CostBasis.QUANTITY,
        Decimal("3"), Decimal(unit_cost)),)))


def _finance_events(db):
    return [json.loads(r[0]) for r in db.execute(
        "SELECT payload_json FROM loss_outbox WHERE event_name="
        "'LOSS_FINANCE_RECOGNITION_REQUESTED' ORDER BY rowid")]


def test_la_revaluacion_nombra_la_valuacion_que_reemplaza():
    db, case, branch, warehouse, actor, line = _db()
    v1 = _value(db, case, branch, warehouse, actor, line, "10")
    v2 = _value(db, case, branch, warehouse, actor, line, "12")
    primero, segundo = _finance_events(db)
    assert "previous_valuation_id" not in primero
    assert segundo["previous_valuation_id"] == v1.entity_id
    assert Decimal(segundo["previous_net_loss_value"]) == Decimal("30")
    assert segundo["entity_id"] == v2.entity_id
    assert LossInventoryRepository(db).latest_valuation(case) == (v2.entity_id, "36")


def test_el_reverso_de_inventario_exige_consumidor():
    assert "LOSS_INVENTORY_REVERSED" in REQUIRES_CONSUMER
