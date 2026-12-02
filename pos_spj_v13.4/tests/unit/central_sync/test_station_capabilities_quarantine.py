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
