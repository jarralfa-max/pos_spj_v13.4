"""Esquema del EAM de Activos: activo, categoría, ubicación, etiqueta y folio (SDLC-ASSET-010).

Sólo la migración 450 llama a ``create_assets_schema``/``seed_asset_categories``.
Born-clean (REGLA CERO): toda identidad es UUIDv7 TEXT con CHECK, sin
identidades enteras ni REAL. Idempotencia de §88: ``UNIQUE(operation_id)``,
``UNIQUE(asset_number)``, ``UNIQUE(serial_number)`` cuando hay serie y
``UNIQUE(tag_number)``.

El activo vive en ``asset_registry`` porque ``assets`` es una tabla legacy
retirada (SDLC-ASSET-004) que no puede volver a crearse.

Mantenimiento, custodia, transferencias, etc. agregan sus propias tablas en sus
ítems; este archivo sólo cubre el registro base.
"""

from __future__ import annotations

from enum import Enum

from backend.domain.assets.enums import (
    AssetAssignmentType,
    AssetCategoryStatus,
    AssetCondition,
    AssetCriticality,
    AssetLocationStatus,
    AssetLocationType,
    AssetMeterType,
    AssetOwnershipType,
    AssetStatus,
    AssetTagStatus,
    AssetTagType,
    AssetTransferStatus,
    AssetWarrantyStatus,
    MaintenanceFrequencyType,
    MaintenancePlanStatus,
    MaintenanceProviderType,
    MaintenanceType,
    MaintenanceWorkOrderStatus,
)
from backend.shared.ids import new_uuid

ASSET_TABLES: tuple[str, ...] = (
    "asset_categories",
    "asset_locations",
    "asset_registry",
    "asset_tags",
    "asset_number_settings",
)

# Seed configurable de §15: datos, no texto fijo en la UI. Se pueden renombrar o
# desactivar como cualquier otra categoría.
SEED_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("TECNOLOGIA", "Tecnología"),
    ("MOBILIARIO", "Mobiliario"),
    ("VEHICULOS", "Vehículos"),
    ("MAQUINARIA", "Maquinaria"),
    ("REFRIGERACION", "Refrigeración"),
    ("BASCULAS", "Básculas"),
    ("INFRAESTRUCTURA", "Infraestructura"),
    ("HERRAMIENTAS", "Herramientas"),
    ("SEGURIDAD", "Seguridad"),
    ("OTROS", "Otros"),
)

_UUID = "length({0})=36 AND lower({0})={0} AND substr({0},15,1)='7'"


def _uuid(column: str) -> str:
    return _UUID.format(column)


def _opt_uuid(column: str) -> str:
    return f"{column} IS NULL OR ({_uuid(column)})"


def _in(column: str, enum: type[Enum]) -> str:
    values = ",".join(f"'{member.value}'" for member in enum)
    return f"{column} IN ({values})"


_DDL = (
    f"""
    CREATE TABLE IF NOT EXISTS asset_categories (
        id                  TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        code                TEXT NOT NULL UNIQUE CHECK(trim(code)<>'' AND code=upper(code)),
        name                TEXT NOT NULL CHECK(trim(name)<>''),
        parent_category_id  TEXT REFERENCES asset_categories(id)
                                 CHECK({_opt_uuid('parent_category_id')}),
        status              TEXT NOT NULL CHECK({_in('status', AssetCategoryStatus)}),
        notes               TEXT NOT NULL DEFAULT '',
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS asset_locations (
        id                  TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        branch_id           TEXT,
        parent_location_id  TEXT REFERENCES asset_locations(id)
                                 CHECK({_opt_uuid('parent_location_id')}),
        code                TEXT NOT NULL CHECK(trim(code)<>''),
        name                TEXT NOT NULL CHECK(trim(name)<>''),
        location_type       TEXT NOT NULL CHECK({_in('location_type', AssetLocationType)}),
        status              TEXT NOT NULL CHECK({_in('status', AssetLocationStatus)}),
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL,
        CHECK((location_type = 'COMPANY') = (branch_id IS NULL)),
        CHECK(location_type <> 'COMPANY' OR parent_location_id IS NULL)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS asset_registry (
        id                          TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_number                TEXT NOT NULL UNIQUE CHECK(trim(asset_number)<>''),
        operation_id                TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        name                        TEXT NOT NULL CHECK(trim(name)<>''),
        asset_category_id           TEXT NOT NULL REFERENCES asset_categories(id),
        description                 TEXT NOT NULL DEFAULT '',
        manufacturer                TEXT NOT NULL DEFAULT '',
        model                       TEXT NOT NULL DEFAULT '',
        serial_number               TEXT,
        acquisition_date            TEXT,
        commissioned_at             TEXT,
        origin_branch_id            TEXT,
        current_branch_id           TEXT,
        current_location_id         TEXT REFERENCES asset_locations(id),
        custodian_user_id           TEXT,
        responsible_employee_id     TEXT,
        supplier_id                 TEXT,
        purchase_reference_id       TEXT,
        financial_asset_id          TEXT,
        status                      TEXT NOT NULL CHECK({_in('status', AssetStatus)}),
        condition                   TEXT NOT NULL CHECK({_in('condition', AssetCondition)}),
        criticality                 TEXT NOT NULL CHECK({_in('criticality', AssetCriticality)}),
        ownership_type              TEXT NOT NULL CHECK({_in('ownership_type', AssetOwnershipType)}),
        warranty_status             TEXT NOT NULL CHECK({_in('warranty_status', AssetWarrantyStatus)}),
        expected_useful_life_months INTEGER CHECK(expected_useful_life_months IS NULL
                                                  OR expected_useful_life_months > 0),
        operational_start_date      TEXT,
        notes                       TEXT NOT NULL DEFAULT '',
        created_by_user_id          TEXT,
        version                     INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
        created_at                  TEXT NOT NULL,
        updated_at                  TEXT NOT NULL
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS asset_tags (
        id               TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id         TEXT NOT NULL REFERENCES asset_registry(id),
        tag_number       TEXT NOT NULL UNIQUE CHECK(trim(tag_number)<>''),
        qr_public_token  TEXT NOT NULL UNIQUE CHECK(length(qr_public_token) >= 32),
        tag_type         TEXT NOT NULL CHECK({_in('tag_type', AssetTagType)}),
        operation_id     TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        barcode_value    TEXT,
        status           TEXT NOT NULL CHECK({_in('status', AssetTagStatus)}),
        replaces_tag_id  TEXT REFERENCES asset_tags(id),
        notes            TEXT NOT NULL DEFAULT '',
        issued_at        TEXT NOT NULL,
        printed_at       TEXT,
        replaced_at      TEXT,
        voided_at        TEXT
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS asset_number_settings (
        id                   TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        branch_id            TEXT NOT NULL UNIQUE CHECK(trim(branch_id)<>''),
        prefix               TEXT NOT NULL CHECK(trim(prefix)<>'' AND prefix=upper(prefix)),
        digits               INTEGER NOT NULL CHECK(digits BETWEEN 4 AND 10),
        include_branch_code  INTEGER NOT NULL CHECK(include_branch_code IN (0,1)),
        updated_by_user_id   TEXT NOT NULL CHECK(trim(updated_by_user_id)<>''),
        updated_at           TEXT NOT NULL
    )
    """,
)

_INDEXES = (
    # §88: la serie es única cuando aplica (hay equipos sin número de serie).
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_registry_serial"
    " ON asset_registry(serial_number)"
    " WHERE serial_number IS NOT NULL AND trim(serial_number) <> ''",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_locations_branch_code"
    " ON asset_locations(branch_id, code) WHERE branch_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_locations_company_code"
    " ON asset_locations(code) WHERE branch_id IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_asset_locations_parent ON asset_locations(parent_location_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_registry_branch ON asset_registry(current_branch_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_registry_custodian ON asset_registry(custodian_user_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_registry_category ON asset_registry(asset_category_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_tags_asset ON asset_tags(asset_id, status)",
)


def create_assets_schema(conn) -> None:
    """Idempotente. La llama la migración 450."""
    for statement in _DDL:
        conn.execute(statement)
    for index in _INDEXES:
        conn.execute(index)


def seed_asset_categories(conn, *, now: str) -> int:
    """Siembra las categorías iniciales que falten (por ``code``). Idempotente."""
    added = 0
    for code, name in SEED_CATEGORIES:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO asset_categories"
            " (id, code, name, status, notes, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (new_uuid(), code, name, AssetCategoryStatus.ACTIVE.value, "", now, now))
        added += cursor.rowcount
    return added


# ── SDLC-ASSET-011 (migración 495): auditoría, outbox e idempotencia ──────────
ASSET_OPERATION_TABLES: tuple[str, ...] = (
    "asset_audit_log",
    "asset_outbox",
    "asset_processed_operations",
    "asset_processed_events",
)

_OPERATIONS_DDL = (
    # §86: quién, quién autorizó, operación, activo, entidad, acción, antes/después,
    # motivo, sucursal, ubicación, estación, cuándo y correlación.
    f"""
    CREATE TABLE IF NOT EXISTS asset_audit_log (
        id                     TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id               TEXT,
        entity_type            TEXT NOT NULL CHECK(trim(entity_type)<>''),
        entity_id              TEXT NOT NULL CHECK(trim(entity_id)<>''),
        action                 TEXT NOT NULL CHECK(trim(action)<>''),
        user_id                TEXT NOT NULL CHECK(trim(user_id)<>''),
        authorized_by_user_id  TEXT,
        operation_id           TEXT NOT NULL CHECK(trim(operation_id)<>''),
        before_json            TEXT,
        after_json             TEXT,
        reason                 TEXT NOT NULL DEFAULT '',
        branch_id              TEXT,
        location_id            TEXT,
        workstation_id         TEXT,
        correlation_id         TEXT NOT NULL CHECK(trim(correlation_id)<>''),
        occurred_at            TEXT NOT NULL
    )
    """,
    # Con reintentos y DEAD_LETTER (no repetir el outbox sin salida de SDLC-SALES-003).
    f"""
    CREATE TABLE IF NOT EXISTS asset_outbox (
        id              TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        event_id        TEXT NOT NULL UNIQUE CHECK({_uuid('event_id')}),
        event_name      TEXT NOT NULL CHECK(trim(event_name)<>''),
        entity_id       TEXT NOT NULL CHECK(trim(entity_id)<>''),
        operation_id    TEXT NOT NULL CHECK(trim(operation_id)<>''),
        payload_json    TEXT NOT NULL CHECK(trim(payload_json)<>''),
        status          TEXT NOT NULL DEFAULT 'PENDING'
                             CHECK(status IN ('PENDING','DISPATCHED','FAILED','DEAD_LETTER')),
        attempt_count   INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
        last_error      TEXT,
        created_at      TEXT NOT NULL,
        dispatched_at   TEXT
    )
    """,
    # §88: una operación se aplica una sola vez, sea cual sea la entidad.
    """
    CREATE TABLE IF NOT EXISTS asset_processed_operations (
        operation_id    TEXT NOT NULL PRIMARY KEY CHECK(trim(operation_id)<>''),
        operation_type  TEXT NOT NULL CHECK(trim(operation_type)<>''),
        entity_id       TEXT NOT NULL CHECK(trim(entity_id)<>''),
        user_id         TEXT NOT NULL CHECK(trim(user_id)<>''),
        processed_at    TEXT NOT NULL
    )
    """,
    # Eventos de otros contextos ya consumidos por Activos (ProcessedEventRepositoryPort).
    """
    CREATE TABLE IF NOT EXISTS asset_processed_events (
        event_id        TEXT NOT NULL PRIMARY KEY CHECK(trim(event_id)<>''),
        event_name      TEXT NOT NULL CHECK(trim(event_name)<>''),
        operation_id    TEXT NOT NULL CHECK(trim(operation_id)<>''),
        processed_at    TEXT NOT NULL
    )
    """,
)

_OPERATIONS_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_asset_audit_entity ON asset_audit_log(entity_type, entity_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_audit_asset ON asset_audit_log(asset_id, occurred_at)",
    "CREATE INDEX IF NOT EXISTS ix_asset_outbox_dispatch ON asset_outbox(status, created_at)",
)


def create_assets_operations_schema(conn) -> None:
    """Idempotente. La llama la migración 495 (SDLC-ASSET-011)."""
    for statement in _OPERATIONS_DDL:
        conn.execute(statement)
    for index in _OPERATIONS_INDEXES:
        conn.execute(index)


# ── SDLC-ASSET-014 (migración 496): custodia y préstamos ─────────────────────
ASSET_CUSTODY_TABLES: tuple[str, ...] = ("asset_assignments", "asset_loans")

_CUSTODY_DDL = (
    # §19: historial completo; devolver cierra la fila, nunca la sobrescribe.
    f"""
    CREATE TABLE IF NOT EXISTS asset_assignments (
        id                       TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id                 TEXT NOT NULL REFERENCES asset_registry(id),
        assignment_type          TEXT NOT NULL CHECK({_in('assignment_type', AssetAssignmentType)}),
        branch_id                TEXT NOT NULL CHECK(trim(branch_id)<>''),
        employee_id              TEXT,
        user_id                  TEXT,
        location_id              TEXT REFERENCES asset_locations(id),
        assigned_by              TEXT,
        condition_at_assignment  TEXT,
        condition_at_return      TEXT,
        notes                    TEXT NOT NULL DEFAULT '',
        operation_id             TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        assigned_at              TEXT NOT NULL,
        returned_at              TEXT,
        returned_by              TEXT,
        CHECK(employee_id IS NOT NULL OR user_id IS NOT NULL)
    )
    """,
    # §21: préstamo temporal con fecha de regreso y autorizador.
    f"""
    CREATE TABLE IF NOT EXISTS asset_loans (
        id                  TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id            TEXT NOT NULL REFERENCES asset_registry(id),
        borrower            TEXT NOT NULL CHECK(trim(borrower)<>''),
        borrower_kind       TEXT NOT NULL CHECK(borrower_kind IN ('EMPLOYEE','USER')),
        branch_id           TEXT,
        expected_return_at  TEXT NOT NULL,
        authorized_by       TEXT NOT NULL CHECK(trim(authorized_by)<>''),
        operation_id        TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        condition_out       TEXT,
        condition_in        TEXT,
        checkout_at         TEXT NOT NULL,
        returned_at         TEXT,
        returned_by         TEXT
    )
    """,
)

_CUSTODY_INDEXES = (
    # Una sola custodia activa y un solo préstamo activo por activo (§88, restricción en BD).
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_assignments_active"
    " ON asset_assignments(asset_id) WHERE returned_at IS NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_loans_active"
    " ON asset_loans(asset_id) WHERE returned_at IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_asset_assignments_asset ON asset_assignments(asset_id, assigned_at)",
    "CREATE INDEX IF NOT EXISTS ix_asset_assignments_employee ON asset_assignments(employee_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_loans_due ON asset_loans(returned_at, expected_return_at)",
)


def create_assets_custody_schema(conn) -> None:
    """Idempotente. La llama la migración 496 (SDLC-ASSET-014)."""
    for statement in _CUSTODY_DDL:
        conn.execute(statement)
    for index in _CUSTODY_INDEXES:
        conn.execute(index)


# ── SDLC-ASSET-015 (migración 497): transferencias entre sucursales ──────────
ASSET_TRANSFER_TABLES: tuple[str, ...] = ("asset_transfers",)

_TRANSFER_DDL = (
    # §20: el activo sólo cambia de sucursal al recibir una transferencia.
    f"""
    CREATE TABLE IF NOT EXISTS asset_transfers (
        id                       TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id                 TEXT NOT NULL REFERENCES asset_registry(id),
        source_branch_id         TEXT NOT NULL CHECK(trim(source_branch_id)<>''),
        destination_branch_id    TEXT NOT NULL CHECK(trim(destination_branch_id)<>''),
        source_location_id       TEXT REFERENCES asset_locations(id),
        destination_location_id  TEXT REFERENCES asset_locations(id),
        requested_by             TEXT NOT NULL CHECK(trim(requested_by)<>''),
        operation_id             TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        approved_by              TEXT,
        shipped_by               TEXT,
        received_by              TEXT,
        condition_out            TEXT,
        condition_in             TEXT,
        notes                    TEXT NOT NULL DEFAULT '',
        status                   TEXT NOT NULL CHECK({_in('status', AssetTransferStatus)}),
        requested_at             TEXT NOT NULL,
        approved_at              TEXT,
        shipped_at               TEXT,
        received_at              TEXT,
        rejected_by              TEXT,
        rejected_at              TEXT,
        returns_to_source        INTEGER NOT NULL DEFAULT 0 CHECK(returns_to_source IN (0,1)),
        CHECK(source_branch_id <> destination_branch_id)
    )
    """,
)

_TRANSFER_INDEXES = (
    # §88 «doble transferencia»: una sola transferencia abierta por activo.
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_asset_transfers_open ON asset_transfers(asset_id)"
    " WHERE status IN ('REQUESTED','APPROVED','PREPARED','IN_TRANSIT')",
    "CREATE INDEX IF NOT EXISTS ix_asset_transfers_source"
    " ON asset_transfers(source_branch_id, status)",
    "CREATE INDEX IF NOT EXISTS ix_asset_transfers_destination"
    " ON asset_transfers(destination_branch_id, status)",
)


def create_assets_transfer_schema(conn) -> None:
    """Idempotente. La llama la migración 497 (SDLC-ASSET-015)."""
    for statement in _TRANSFER_DDL:
        conn.execute(statement)
    for index in _TRANSFER_INDEXES:
        conn.execute(index)


# ── SDLC-ASSET-016 (migración 498): planes y órdenes de trabajo ──────────────
ASSET_MAINTENANCE_TABLES: tuple[str, ...] = (
    "maintenance_plans",
    "maintenance_work_orders",
    "maintenance_work_order_tasks",
    "maintenance_work_order_executions",
    "maintenance_work_order_resources",
)

#: Importe como texto Decimal no negativo (nunca REAL).
_MONEY = "({0} IS NULL OR (trim({0})<>'' AND {0} NOT LIKE '-%'))"

_MAINTENANCE_DDL = (
    # §23: plan preventivo. Costos como TEXT Decimal, nunca REAL.
    f"""
    CREATE TABLE IF NOT EXISTS maintenance_plans (
        id                          TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id                    TEXT NOT NULL REFERENCES asset_registry(id),
        maintenance_type            TEXT NOT NULL CHECK({_in('maintenance_type', MaintenanceType)}),
        frequency_type              TEXT NOT NULL CHECK({_in('frequency_type', MaintenanceFrequencyType)}),
        frequency_value             INTEGER,
        meter_trigger               TEXT,
        next_due_at                 TEXT,
        priority                    TEXT NOT NULL CHECK({_in('priority', AssetCriticality)}),
        estimated_duration_minutes  INTEGER,
        estimated_cost              TEXT CHECK({_MONEY.format('estimated_cost')}),
        currency_code               TEXT NOT NULL DEFAULT 'MXN',
        assigned_team               TEXT,
        external_provider_id        TEXT,
        instructions                TEXT NOT NULL DEFAULT '',
        status                      TEXT NOT NULL CHECK({_in('status', MaintenancePlanStatus)}),
        operation_id                TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        created_by_user_id          TEXT,
        version                     INTEGER NOT NULL DEFAULT 1,
        created_at                  TEXT NOT NULL,
        updated_at                  TEXT NOT NULL
    )
    """,
    # §24-25: orden de trabajo con folio por sucursal.
    f"""
    CREATE TABLE IF NOT EXISTS maintenance_work_orders (
        id                    TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        work_order_number     TEXT NOT NULL UNIQUE CHECK(trim(work_order_number)<>''),
        asset_id              TEXT NOT NULL REFERENCES asset_registry(id),
        branch_id             TEXT,
        maintenance_plan_id   TEXT REFERENCES maintenance_plans(id),
        plan_due_key          TEXT,
        maintenance_type      TEXT NOT NULL CHECK({_in('maintenance_type', MaintenanceType)}),
        priority              TEXT NOT NULL CHECK({_in('priority', AssetCriticality)}),
        status                TEXT NOT NULL CHECK({_in('status', MaintenanceWorkOrderStatus)}),
        description           TEXT NOT NULL DEFAULT '',
        reported_issue        TEXT NOT NULL DEFAULT '',
        provider_type         TEXT NOT NULL CHECK({_in('provider_type', MaintenanceProviderType)}),
        scheduled_at          TEXT,
        started_at            TEXT,
        completed_at          TEXT,
        assigned_employee_id  TEXT,
        external_supplier_id  TEXT,
        estimated_cost        TEXT CHECK({_MONEY.format('estimated_cost')}),
        actual_cost           TEXT CHECK({_MONEY.format('actual_cost')}),
        currency_code         TEXT NOT NULL DEFAULT 'MXN',
        downtime_minutes      INTEGER CHECK(downtime_minutes IS NULL OR downtime_minutes >= 0),
        resolution            TEXT NOT NULL DEFAULT '',
        root_cause            TEXT NOT NULL DEFAULT '',
        created_by_user_id    TEXT,
        approved_by_user_id   TEXT,
        operation_id          TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        version               INTEGER NOT NULL DEFAULT 1,
        created_at            TEXT NOT NULL,
        updated_at            TEXT NOT NULL
    )
    """,
    # §22 MaintenanceTask: pasos de la orden; se cierran, nunca se borran.
    f"""
    CREATE TABLE IF NOT EXISTS maintenance_work_order_tasks (
        id             TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        work_order_id  TEXT NOT NULL REFERENCES maintenance_work_orders(id),
        sequence       INTEGER NOT NULL,
        description    TEXT NOT NULL CHECK(trim(description)<>''),
        status         TEXT NOT NULL CHECK(status IN ('PENDING','DONE','SKIPPED')),
        completed_by   TEXT,
        completed_at   TEXT,
        notes          TEXT NOT NULL DEFAULT '',
        UNIQUE(work_order_id, sequence)
    )
    """,
    # §22 MaintenanceExecution: tramos de trabajo (iniciar/reanudar → pausar/completar).
    f"""
    CREATE TABLE IF NOT EXISTS maintenance_work_order_executions (
        id             TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        work_order_id  TEXT NOT NULL REFERENCES maintenance_work_orders(id),
        started_by     TEXT NOT NULL,
        started_at     TEXT NOT NULL,
        ended_at       TEXT,
        ended_by       TEXT,
        end_reason     TEXT NOT NULL DEFAULT ''
    )
    """,
    # §22 MaintenanceResource: mano de obra/herramienta/servicio (sin refacciones, ASSET-020).
    f"""
    CREATE TABLE IF NOT EXISTS maintenance_work_order_resources (
        id             TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        work_order_id  TEXT NOT NULL REFERENCES maintenance_work_orders(id),
        resource_type  TEXT NOT NULL CHECK(resource_type IN ('LABOR','TOOL','SERVICE','OTHER')),
        description    TEXT NOT NULL CHECK(trim(description)<>''),
        quantity       TEXT NOT NULL CHECK(trim(quantity)<>''),
        unit_cost      TEXT NOT NULL CHECK({_MONEY.format('unit_cost')}),
        currency_code  TEXT NOT NULL DEFAULT 'MXN',
        employee_id    TEXT,
        supplier_id    TEXT,
        recorded_by    TEXT,
        recorded_at    TEXT NOT NULL
    )
    """,
)

_MAINTENANCE_INDEXES = (
    # Una sola OT por plan y vencimiento (idempotencia del generador, SDLC-ASSET-017).
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_maintenance_wo_plan_due"
    " ON maintenance_work_orders(maintenance_plan_id, plan_due_key)"
    " WHERE maintenance_plan_id IS NOT NULL AND plan_due_key IS NOT NULL",
    # Un solo tramo de trabajo abierto por orden.
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_maintenance_execution_open"
    " ON maintenance_work_order_executions(work_order_id) WHERE ended_at IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_maintenance_plans_asset ON maintenance_plans(asset_id, status)",
    "CREATE INDEX IF NOT EXISTS ix_maintenance_plans_due ON maintenance_plans(status, next_due_at)",
    "CREATE INDEX IF NOT EXISTS ix_maintenance_wo_asset ON maintenance_work_orders(asset_id, status)",
    "CREATE INDEX IF NOT EXISTS ix_maintenance_wo_branch"
    " ON maintenance_work_orders(branch_id, status)",
    "CREATE INDEX IF NOT EXISTS ix_maintenance_wo_tasks"
    " ON maintenance_work_order_tasks(work_order_id, sequence)",
    "CREATE INDEX IF NOT EXISTS ix_maintenance_wo_resources"
    " ON maintenance_work_order_resources(work_order_id)",
)


def create_assets_maintenance_schema(conn) -> None:
    """Idempotente. La llama la migración 498 (SDLC-ASSET-016)."""
    for statement in _MAINTENANCE_DDL:
        conn.execute(statement)
    for index in _MAINTENANCE_INDEXES:
        conn.execute(index)


# ── SDLC-ASSET-017 (migración 499): medidores y disparo por umbral ───────────
ASSET_METER_TABLES: tuple[str, ...] = ("asset_meters", "asset_meter_readings")

#: Columnas del disparo estructurado por medidor que la 499 agrega a ``maintenance_plans``.
MAINTENANCE_PLAN_METER_COLUMNS: tuple[tuple[str, str], ...] = (
    ("meter_id", "TEXT REFERENCES asset_meters(id)"),
    ("meter_interval", "TEXT"),
    ("meter_next_due", "TEXT"),
)

_METER_DDL = (
    # §39: lectura acumulada como texto Decimal; nunca baja.
    f"""
    CREATE TABLE IF NOT EXISTS asset_meters (
        id               TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        asset_id         TEXT NOT NULL REFERENCES asset_registry(id),
        meter_type       TEXT NOT NULL CHECK({_in('meter_type', AssetMeterType)}),
        unit_label       TEXT NOT NULL CHECK(trim(unit_label)<>''),
        current_reading  TEXT NOT NULL DEFAULT '0' CHECK(current_reading NOT LIKE '-%'),
        operation_id     TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL,
        UNIQUE(asset_id, meter_type, unit_label)
    )
    """,
    f"""
    CREATE TABLE IF NOT EXISTS asset_meter_readings (
        id             TEXT NOT NULL PRIMARY KEY CHECK({_uuid('id')}),
        meter_id       TEXT NOT NULL REFERENCES asset_meters(id),
        asset_id       TEXT NOT NULL REFERENCES asset_registry(id),
        reading_value  TEXT NOT NULL CHECK(trim(reading_value)<>'' AND reading_value NOT LIKE '-%'),
        recorded_by    TEXT NOT NULL CHECK(trim(recorded_by)<>''),
        operation_id   TEXT NOT NULL UNIQUE CHECK(trim(operation_id)<>''),
        reading_at     TEXT NOT NULL,
        notes          TEXT NOT NULL DEFAULT ''
    )
    """,
)

_METER_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_asset_meters_asset ON asset_meters(asset_id)",
    "CREATE INDEX IF NOT EXISTS ix_asset_meter_readings_meter"
    " ON asset_meter_readings(meter_id, reading_at)",
)


def create_assets_meter_schema(conn) -> None:
    """Idempotente. La llama la migración 499 (SDLC-ASSET-017)."""
    for statement in _METER_DDL:
        conn.execute(statement)
    for index in _METER_INDEXES:
        conn.execute(index)


# ── OT que retiene al activo en mantenimiento (migración 500, decisión 2026-12-08) ──
#: Columna que la 500 agrega a ``maintenance_work_orders``: estado del activo antes de
#: la primera OT iniciada; al terminar la última OT abierta el activo regresa ahí.
MAINTENANCE_WORK_ORDER_HOLD_COLUMNS: tuple[tuple[str, str], ...] = (
    ("asset_status_before_maintenance",
     "TEXT CHECK(asset_status_before_maintenance IS NULL OR "
     f"{_in('asset_status_before_maintenance', AssetStatus)})"),
)
