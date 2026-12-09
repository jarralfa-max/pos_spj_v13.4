"""Arnés común de las pruebas de casos de uso de Activos (SDLC-ASSET-014+).

Base nacida con la cadena completa de migraciones (m000 + motor) en memoria;
cada prueba trabaja sobre una copia. Nunca toca un ``.db`` real.
"""

from __future__ import annotations

import sqlite3

from backend.application.assets.authorization import AssetAuthorizationPolicy
from backend.application.assets.outbox_dispatcher import drain_asset_outbox
from backend.application.assets.scopes import AssetDataScope, AssetScopeLevel
from backend.application.assets.use_cases import AssetCommandContext, CreateAssetUseCase
from backend.infrastructure.db.repositories.assets import (
    AssetsUnitOfWork,
    SqliteAssetCategoryRepository,
)
from backend.shared.events.application_bus import ApplicationEventBus
from backend.shared.ids import new_uuid


def migrated_connection() -> sqlite3.Connection:
    import migrations.m000_base_schema as base
    from migrations import engine as migrator

    conn = sqlite3.connect(":memory:")
    base.up(conn)
    conn.commit()
    migrator.up(conn)
    conn.commit()
    return conn


def copy_of(source: sqlite3.Connection) -> sqlite3.Connection:
    mem = sqlite3.connect(":memory:")
    source.backup(mem)
    mem.execute("PRAGMA foreign_keys=ON")
    return mem


class Checker:
    def __init__(self, granted=None):
        self.granted = set(granted) if granted is not None else None

    def has_permission(self, user_id, code):
        return self.granted is None or code in self.granted


class Scope:
    def __init__(self, branches=None):
        self.branches = branches

    def resolve(self, user_id, permission):
        if self.branches is None:
            return AssetDataScope(level=AssetScopeLevel.COMPANY)
        return AssetDataScope(level=AssetScopeLevel.BRANCH, branch_ids=tuple(self.branches))


def branch(conn) -> str:
    branch_id = new_uuid()
    conn.execute("INSERT INTO sucursales (id, nombre) VALUES (?, 'Sucursal')", (branch_id,))
    conn.commit()
    return branch_id


def employee(conn, branch_id: str, *, active: bool = True, name: str = "Ana") -> str:
    employee_id = new_uuid()
    conn.execute(
        "INSERT INTO employees (id, employee_code, first_name, last_name, branch_id,"
        " contract_type, payment_frequency, hire_date, active, created_at, updated_at)"
        " VALUES (?,?,?,?,?,'PERMANENT','WEEKLY','2026-01-01',?,'x','x')",
        (employee_id, f"E-{employee_id[-6:]}", name, "López", branch_id, 1 if active else 0))
    conn.commit()
    return employee_id


def build(conn, cls, *, checker=None, scope=None, bus=None, **extra):
    bus = bus or ApplicationEventBus()
    return cls(lambda: AssetsUnitOfWork(conn), AssetAuthorizationPolicy(checker or Checker()),
               scope or Scope(), after_commit=lambda: drain_asset_outbox(conn, bus), **extra)


def ctx(user: str = "u-1", op: str | None = None, **kw) -> AssetCommandContext:
    return AssetCommandContext(user_id=user, operation_id=op or new_uuid(), **kw)


def create_available_asset(conn, branch_id: str, *, name: str = "Laptop") -> str:
    from backend.application.assets.use_cases import CommissionAssetUseCase

    category = SqliteAssetCategoryRepository(conn).get_by_code("TECNOLOGIA").id
    created = build(conn, CreateAssetUseCase).execute(
        ctx(), name=name, asset_category_id=category, branch_id=branch_id)
    assert created.success, created.message
    commissioned = build(conn, CommissionAssetUseCase).execute(ctx(), created.entity_id)
    assert commissioned.success, commissioned.message
    return created.entity_id


def count(conn, sql: str, params: tuple = ()) -> int:
    return conn.execute(sql, params).fetchone()[0]
