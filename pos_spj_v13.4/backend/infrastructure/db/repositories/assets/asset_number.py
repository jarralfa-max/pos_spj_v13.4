"""Folio operativo del activo por sucursal (§13, SDLC-ASSET-010).

``ACT-QRO-000234``: prefijo y dígitos configurables por sucursal en
``asset_number_settings`` (decisión 2026-11-02: lo configura el gerente; la
pantalla y su permiso ``ACTIVOS.configuracion.editar`` llegan con
SDLC-ASSET-031). Sin configuración: ``ACT``, 6 dígitos y código de sucursal.
El código de sucursal es el de Configuración → Empresa y sucursales
(``branch_profiles``); sin código, la serie es el prefijo a secas.

El consecutivo usa el contador seguro de documentos
(``document_number_sequences``, un ``UPDATE ... RETURNING`` atómico por serie):
se reserva en la transacción del llamador, así que si el alta no se confirma
el número tampoco avanza. Nunca ``MAX()+1`` ni ``ACT-{uuid[:8]}``.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from backend.domain.assets.value_objects.asset_number_format import AssetNumberFormat
from backend.domain.document_output.entities.document_number_sequence import (
    DocumentNumberSequence,
)
from backend.infrastructure.db.repositories.assets.base import AssetsRepositoryBase
from backend.infrastructure.db.repositories.document_output.branch_document_folio import (
    branch_folio_prefix,
)
from backend.infrastructure.db.repositories.document_output.document_number_sequence_repository import (  # noqa: E501
    SqliteDocumentNumberSequenceRepository,
)
from backend.shared.ids import new_uuid


#: Prefijo de la fila de ``document_number_sequences`` de cada serie de Activos.
SEQUENCE_NAMESPACE = "ACTIVOS:"


class SqliteAssetNumberSettingsRepository(AssetsRepositoryBase):
    def get(self, branch_id: str) -> AssetNumberFormat | None:
        row = self._query_one(
            "SELECT prefix, digits, include_branch_code FROM asset_number_settings"
            " WHERE branch_id=?", (branch_id,))
        if row is None:
            return None
        return AssetNumberFormat(prefix=row["prefix"], digits=row["digits"],
                                 include_branch_code=bool(row["include_branch_code"]))

    def save(self, branch_id: str, number_format: AssetNumberFormat, *,
             updated_by_user_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._execute(
            "INSERT INTO asset_number_settings (id, branch_id, prefix, digits,"
            " include_branch_code, updated_by_user_id, updated_at) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(branch_id) DO UPDATE SET prefix=excluded.prefix,"
            " digits=excluded.digits, include_branch_code=excluded.include_branch_code,"
            " updated_by_user_id=excluded.updated_by_user_id, updated_at=excluded.updated_at",
            (new_uuid(), branch_id, number_format.prefix, number_format.digits,
             1 if number_format.include_branch_code else 0, updated_by_user_id, now))


class AssetNumberGenerator:
    def __init__(self, connection, settings: SqliteAssetNumberSettingsRepository | None = None):
        self._conn = connection
        self._settings = settings or SqliteAssetNumberSettingsRepository(connection)
        self._sequences = SqliteDocumentNumberSequenceRepository(connection)

    def format_for(self, branch_id: str) -> AssetNumberFormat:
        return self._settings.get(branch_id) or AssetNumberFormat()

    def next_number(self, branch_id: str) -> str:
        number_format = self.format_for(branch_id)
        series = (branch_folio_prefix(self._conn, number_format.prefix, branch_id)
                  if number_format.include_branch_code else number_format.prefix)
        # Contador propio de Activos: aunque el gerente elija un prefijo que use
        # otro documento (p. ej. «V» de ventas), nunca comparten consecutivo.
        key = f"{SEQUENCE_NAMESPACE}{series}"
        sequence = self._sequences.get_by_prefix(key)
        if sequence is None:
            sequence = DocumentNumberSequence.create(prefix=key)
            try:
                self._sequences.save(sequence)
            except sqlite3.IntegrityError:
                # Otra estación creó la serie al mismo tiempo: se usa la suya.
                sequence = self._sequences.get_by_prefix(key)
        number = self._sequences.reserve_and_get(sequence.id, period_key="")
        return number_format.render(series, number)
