"""SDLC-SEC-003 (decisión 2026-12-01): el central valida cada sobre contra las
capacidades de la estación (derivadas de su tipo); un hecho no permitido va a
cuarentena —se guarda, no se borra— y queda como conflicto para el administrador.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backend.application.sync.central_ingestion import CentralIngestionService
from backend.application.sync.station_admin import CentralStationAdmin
from backend.domain.sync.station_capabilities import (
    CAPABILITIES_BY_STATION_TYPE,
    allows_context,
    capabilities_for,
)
from backend.shared.ids import new_uuid
from backend.shared.sync.replication_envelope import ReplicationEnvelope
from tests.unit.central_sync.memory_inbox import MemoryCentralInbox

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def test_capabilities_by_station_type_match_the_decision():
    assert CAPABILITIES_BY_STATION_TYPE["POS"] == {"SALES", "CASH", "RETURNS", "CUSTOMERS"}
    assert CAPABILITIES_BY_STATION_TYPE["WAREHOUSE"] == {"INVENTORY", "RECEIVING", "TRANSFERS"}
    assert CAPABILITIES_BY_STATION_TYPE["PRODUCTION"] == {"PRODUCTION", "BUTCHERY", "LOSSES"}
    assert CAPABILITIES_BY_STATION_TYPE["LOGISTICS"] == {"ORDERS_DELIVERY", "TRANSFERS"}
    assert CAPABILITIES_BY_STATION_TYPE["BACK_OFFICE"] == {"PURCHASING", "FINANCE", "HR",
                                                          "PRICING"}
    assert CAPABILITIES_BY_STATION_TYPE["KIOSK"] == frozenset()
    otras = set().union(*(v for k, v in CAPABILITIES_BY_STATION_TYPE.items() if k != "ADMIN"))
    assert CAPABILITIES_BY_STATION_TYPE["ADMIN"] == otras | {"CONFIGURATION"}


@pytest.mark.parametrize("tipo,contexto,permitido", [
    ("POS", "sales.sale", True), ("POS", "cash_register.shift", True),
    ("POS", "customers.customer", True), ("POS", "hr.employee", False),
    ("POS", "procurement.purchase", False), ("POS", "organization.org_unit", False),
    ("WAREHOUSE", "transfers.transfer", True), ("WAREHOUSE", "sales.sale", False),
    ("PRODUCTION", "meat_processing.processing_order", True),
    ("PRODUCTION", "losses.loss_case", True),
    ("LOGISTICS", "orders_delivery.order", True), ("LOGISTICS", "hr.employee", False),
    ("BACK_OFFICE", "procurement.purchase", True), ("BACK_OFFICE", "pricing.price_list", True),
    ("BACK_OFFICE", "cash_register.shift", False),
    ("ADMIN", "organization.org_unit", True), ("ADMIN", "sales.sale", True),
    ("KIOSK", "sales.sale", False), (None, "sales.sale", False), ("RARO", "sales.sale", False),
])
def test_context_allowed_by_station_type(tipo, contexto, permitido):
    assert allows_context(capabilities_for(tipo), contexto) is permitido


def test_stored_capabilities_win_over_type():
    assert capabilities_for("POS", ["finance"]) == {"FINANCE"}
    assert capabilities_for("POS", ["INVENTADA"]) == frozenset()     # falla cerrado


def _sobre(repo, emitida, aggregate_type, seq):
    return ReplicationEnvelope(
        event_id=new_uuid(), operation_id=new_uuid(), event_type="X_HAPPENED",
        schema_version=1, aggregate_type=aggregate_type, aggregate_id=new_uuid(),
        aggregate_version=1, branch_id=emitida.branch_id, workstation_id=emitida.station_id,
        sequence_no=seq, occurred_at=T0, actor_id=new_uuid(), payload={"a": 1}).to_dict()


def test_disallowed_fact_goes_to_quarantine_and_is_kept():
    repo = MemoryCentralInbox()
    emitida = CentralStationAdmin(repo).register(station_id=new_uuid(), branch_id=new_uuid())
    servicio = CentralIngestionService(repo)
    estacion = repo.get_station(emitida.station_id)
    assert estacion["workstation_type"] == "POS"
    ok = _sobre(repo, emitida, "sales.sale", 1)
    malo = _sobre(repo, emitida, "hr.employee", 2)
    acuses = servicio.ingest(estacion, [ok, malo], now=T0).acks
    assert acuses[0].outcome.value == "ACCEPTED"
    assert acuses[1].outcome.value == "CONFLICT"
    assert acuses[1].error_code == "CAPABILITY_NOT_ALLOWED"
    guardado = repo.facts[malo["event_id"]]                    # no se borra
    assert guardado["status"] == "CONFLICT"
    assert guardado["error_code"] == "CAPABILITY_NOT_ALLOWED"
    aviso = [c for c in repo.conflicts if c["event_id"] == malo["event_id"]]
    assert aviso and aviso[0]["kind"] == "CAPABILITY_NOT_ALLOWED"
    assert aviso[0]["details"]["aggregate_type"] == "hr.employee"
    # Reenviarlo no duplica la cuarentena.
    servicio.ingest(repo.get_station(emitida.station_id), [malo], now=T0)
    assert len([c for c in repo.conflicts if c["event_id"] == malo["event_id"]]) == 1


def test_station_without_type_and_capabilities_sends_nothing():
    repo = MemoryCentralInbox()
    emitida = CentralStationAdmin(repo).register(station_id=new_uuid(), branch_id=new_uuid())
    repo.stations[emitida.station_id]["workstation_type"] = None
    acuse = CentralIngestionService(repo).ingest(
        repo.get_station(emitida.station_id), [_sobre(repo, emitida, "sales.sale", 1)],
        now=T0).acks[0]
    assert acuse.error_code == "CAPABILITY_NOT_ALLOWED"


def test_admin_registration_validates_type():
    with pytest.raises(ValueError):
        CentralStationAdmin(MemoryCentralInbox()).register(
            station_id=new_uuid(), branch_id=new_uuid(), workstation_type="CAJA")


def test_pg_migration_p007_is_registered_after_p006():
    from backend.infrastructure.db.migrations.engine import PG_MIGRATIONS

    versiones = [m.version for m in PG_MIGRATIONS]
    assert versiones.index("p007") == versiones.index("p006") + 1


# ── Fase C (respuesta del 2026-12-01): consecuencias sólo con su operación de origen ──
# Formas reales de los payloads (ver bitácora): el asiento lleva `source_module` +
# `source_document_id` (posting_engine._publish); el movimiento de inventario
# `document_module` + `source_document_id` (movement_posting); los puntos,
# `ledger.sale_id` (loyalty/_base._ledger_fields).

VENTA = new_uuid()

ASIENTO_DE_VENTA = {"journal_entry_id": new_uuid(), "source_module": "sales",
                    "source_document_id": VENTA, "posting_purpose": "SALE_REVENUE"}
ASIENTO_SUELTO = {"journal_entry_id": new_uuid(), "source_module": "finance",
                  "source_document_id": new_uuid(), "posting_purpose": "MANUAL"}
MOVIMIENTO_DE_VENTA = {"source_module": "inventory", "document_module": "sales",
                       "source_document_type": "SALE", "source_document_id": VENTA,
                       "movement_type": "SALE_ISSUE"}
AJUSTE_MANUAL = {"source_module": "inventory", "document_module": "inventory",
                 "source_document_type": "ADJUSTMENT", "source_document_id": new_uuid(),
                 "movement_type": "ADJUSTMENT_IN"}
PUNTOS_DE_VENTA = {"ledger": {"transaction_type": "EARN", "points_amount": "10",
                              "sale_id": VENTA}}
PUNTOS_SIN_VENTA = {"ledger": {"transaction_type": "ADJUSTMENT", "points_amount": "500",
                               "sale_id": None}}


@pytest.mark.parametrize("tipo,agregado,payload,permitido", [
    ("POS", "finance.ledger", ASIENTO_DE_VENTA, True),
    ("POS", "inventory.stock", MOVIMIENTO_DE_VENTA, True),
    ("POS", "loyalty.membership", PUNTOS_DE_VENTA, True),
    ("POS", "finance.ledger", ASIENTO_SUELTO, False),
    ("POS", "inventory.stock", AJUSTE_MANUAL, False),
    ("POS", "loyalty.membership", PUNTOS_SIN_VENTA, False),
    ("POS", "finance.ledger", {"a": 1}, False),
    # el identificador de origen es obligatorio, no basta el módulo
    ("POS", "finance.ledger", {"source_module": "sales", "source_document_id": ""}, False),
    # el corte de caja asienta con source_module «cash» (cash_shift_closed_handler)
    ("POS", "finance.ledger", {"source_module": "cash", "source_document_id": new_uuid()},
     True),
    # una consecuencia de una operación que la estación NO tiene también va a cuarentena
    ("POS", "finance.ledger", {"source_module": "hr", "source_document_id": new_uuid()},
     False),
    ("BACK_OFFICE", "finance.ledger", ASIENTO_SUELTO, True),      # su propia área
    ("WAREHOUSE", "inventory.stock", AJUSTE_MANUAL, True),
    ("PRODUCTION", "inventory.stock", MOVIMIENTO_DE_VENTA, False),
    ("ADMIN", "inventory.stock", AJUSTE_MANUAL, True),
])
def test_consequences_need_the_origin_operation(tipo, agregado, payload, permitido):
    from backend.domain.sync.station_capabilities import allows_fact

    assert allows_fact(capabilities_for(tipo), agregado, payload) is permitido


def test_sale_reservation_events_carry_their_origin():
    """Las reservas de la venta (cobro POS) no llevaban de qué documento eran."""
    from backend.domain.sync.station_capabilities import allows_fact

    reserva = {"source_module": "inventory", "source_document_type": "SALE",
               "source_document_id": VENTA}
    assert allows_fact(capabilities_for("POS"), "inventory.stock", reserva) is True


def _sobre_con(emitida, aggregate_type, seq, payload):
    return ReplicationEnvelope(
        event_id=new_uuid(), operation_id=new_uuid(), event_type="X_HAPPENED",
        schema_version=1, aggregate_type=aggregate_type, aggregate_id=new_uuid(),
        aggregate_version=1, branch_id=emitida.branch_id, workstation_id=emitida.station_id,
        sequence_no=seq, occurred_at=T0, actor_id=new_uuid(), payload=payload).to_dict()


def test_pos_ingestion_accepts_sale_consequences_and_quarantines_loose_ones():
    repo = MemoryCentralInbox()
    emitida = CentralStationAdmin(repo).register(station_id=new_uuid(), branch_id=new_uuid())
    servicio = CentralIngestionService(repo)
    sobres = [_sobre_con(emitida, "finance.ledger", 1, ASIENTO_DE_VENTA),
              _sobre_con(emitida, "inventory.stock", 2, MOVIMIENTO_DE_VENTA),
              _sobre_con(emitida, "loyalty.membership", 3, PUNTOS_DE_VENTA),
              _sobre_con(emitida, "finance.ledger", 4, ASIENTO_SUELTO),
              _sobre_con(emitida, "inventory.stock", 5, AJUSTE_MANUAL),
              _sobre_con(emitida, "loyalty.membership", 6, PUNTOS_SIN_VENTA)]
    acuses = servicio.ingest(repo.get_station(emitida.station_id), sobres, now=T0).acks
    assert [a.outcome.value for a in acuses] == ["ACCEPTED"] * 3 + ["CONFLICT"] * 3
    for sobre in sobres[3:]:
        assert repo.facts[sobre["event_id"]]["error_code"] == "CAPABILITY_NOT_ALLOWED"
        aviso = [c for c in repo.conflicts if c["event_id"] == sobre["event_id"]][0]
        assert aviso["details"]["reason"] == "CONSEQUENCE_WITHOUT_ALLOWED_ORIGIN"


# ── SDLC-SYNC-006 (criterio 5): fotos de seguridad ──────────────────────────
def _foto(emitida, seq, *, baseline_run=None):
    payload = {"snapshot": {"role_id": new_uuid(), "name": "x", "active": True,
                            "granted_codes": []},
               "base_event_id": None, "changed_at": T0.isoformat(),
               "baseline": baseline_run is not None, "baseline_run_id": baseline_run}
    return _sobre_con(emitida, "security.role", seq, payload)


def _estacion(repo, tipo):
    emitida = CentralStationAdmin(repo).register(station_id=new_uuid(), branch_id=new_uuid(),
                                                 workstation_type=tipo)
    return emitida, CentralIngestionService(repo)


def test_security_snapshot_from_pos_goes_to_quarantine():
    repo = MemoryCentralInbox()
    emitida, servicio = _estacion(repo, "POS")
    sobre = _foto(emitida, 1)
    acuse = servicio.ingest(repo.get_station(emitida.station_id), [sobre], now=T0).acks[0]
    assert (acuse.outcome.value, acuse.error_code) == ("CONFLICT", "CAPABILITY_NOT_ALLOWED")
    assert repo.facts[sobre["event_id"]]["status"] == "CONFLICT"


def test_security_snapshot_from_admin_is_accepted():
    repo = MemoryCentralInbox()
    emitida, servicio = _estacion(repo, "ADMIN")
    acuse = servicio.ingest(repo.get_station(emitida.station_id), [_foto(emitida, 1)],
                            now=T0).acks[0]
    assert acuse.outcome.value == "ACCEPTED"
    assert allows_context(capabilities_for("ADMIN"), "security.user")
    assert not allows_context(capabilities_for("BACK_OFFICE"), "security.user")


def test_first_baseline_from_any_enrolled_station_is_accepted_and_a_second_is_not():
    repo = MemoryCentralInbox()
    emitida, servicio = _estacion(repo, "POS")
    primera, segunda = new_uuid(), new_uuid()
    acuses = servicio.ingest(repo.get_station(emitida.station_id),
                             [_foto(emitida, 1, baseline_run=primera),
                              _foto(emitida, 2, baseline_run=primera)], now=T0).acks
    assert [a.outcome.value for a in acuses] == ["ACCEPTED", "ACCEPTED"]
    assert repo.security_baseline_run(emitida.station_id) == primera

    otra = _foto(emitida, 3, baseline_run=segunda)
    acuse = servicio.ingest(repo.get_station(emitida.station_id), [otra], now=T0).acks[0]
    assert (acuse.outcome.value, acuse.error_code) == ("CONFLICT", "CAPABILITY_NOT_ALLOWED")
    aviso = [c for c in repo.conflicts if c["event_id"] == otra["event_id"]][0]
    assert aviso["details"]["reason"] == "SECURITY_BASELINE_ALREADY_RECEIVED"
    # Un cambio normal (no inventario) desde la caja sigue en cuarentena.
    normal = servicio.ingest(repo.get_station(emitida.station_id), [_foto(emitida, 4)],
                             now=T0).acks[0]
    assert normal.error_code == "CAPABILITY_NOT_ALLOWED"
