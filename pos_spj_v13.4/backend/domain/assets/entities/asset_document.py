"""AssetDocument — invoices, manuals, photos, certificates, etc. (ASSET-9, §42-43).

``storage_reference`` is an opaque token from a DocumentStorageGateway (a
later infrastructure phase) — never a raw filesystem path stored directly
(§42 forbids that). Every file must carry MIME type, size and hash (§43).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from backend.domain.assets.enums import AssetDocumentType
from backend.domain.assets.exceptions import AssetDomainError
from backend.domain.assets.services.asset_file_policy import (
    MB,
    SUPPORTED_TYPES,
    AssetFileKind,
    AssetFileLimits,
)
from backend.shared.ids import new_uuid

# SDLC-ASSET-009 (decisión 2026-12-01): fotos JPG/PNG/WEBP/HEIC hasta 10 MB y
# documentos PDF/JPG/PNG/DOCX/XLSX hasta 25 MB, configurables por empresa
# (`AssetFileLimits`). El tipo real lo verifica `verify_asset_file` al subir; aquí
# se exige que el MIME y el tamaño registrados estén dentro de esos límites.
_MIME_TOKEN = r"[A-Za-z0-9!#$&^_.+-]+"
_MIME_RE = re.compile(rf"^{_MIME_TOKEN}/{_MIME_TOKEN}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _normalize_sha256(file_hash: str) -> str:
    """SDLC-ASSET-009: el hash es un SHA-256 en hex (opcional prefijo ``sha256:``)."""
    value = (file_hash or "").strip().lower()
    if value.startswith("sha256:"):
        value = value[len("sha256:"):]
    if not _SHA256_RE.match(value):
        raise AssetDomainError("AssetDocument.file_hash must be a SHA-256 hex digest")
    return value


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class AssetDocument:
    id: str
    asset_id: str
    document_type: AssetDocumentType
    storage_reference: str
    mime_type: str
    size_bytes: int
    file_hash: str
    uploaded_by: str
    operation_id: str
    description: str = ""
    uploaded_at: str = field(default_factory=_utcnow)

    @classmethod
    def create(cls, asset_id: str, document_type: AssetDocumentType, storage_reference: str,
               mime_type: str, size_bytes: int, file_hash: str, uploaded_by: str,
               operation_id: str, *, description: str = "",
               limits: AssetFileLimits | None = None) -> "AssetDocument":
        if not asset_id:
            raise AssetDomainError("AssetDocument.asset_id is required")
        if not storage_reference:
            raise AssetDomainError("AssetDocument.storage_reference is required")
        if not mime_type:
            raise AssetDomainError("AssetDocument.mime_type is required")
        mime_type = mime_type.strip().lower()
        if not _MIME_RE.match(mime_type):
            raise AssetDomainError("AssetDocument.mime_type must look like type/subtype")
        if size_bytes <= 0:
            raise AssetDomainError("AssetDocument.size_bytes must be positive")
        kind = (AssetFileKind.PHOTO if document_type is AssetDocumentType.PHOTO
                else AssetFileKind.DOCUMENT)
        max_bytes, allowed = (limits or AssetFileLimits()).for_kind(kind)
        if size_bytes > max_bytes:
            raise AssetDomainError(
                f"AssetDocument.size_bytes exceeds the maximum allowed ({max_bytes // MB} MB)")
        if mime_type not in {SUPPORTED_TYPES[t] for t in allowed}:
            raise AssetDomainError(
                f"AssetDocument.mime_type {mime_type} is not allowed for {kind.value.lower()}")
        if not file_hash:
            raise AssetDomainError("AssetDocument.file_hash is required")
        file_hash = _normalize_sha256(file_hash)
        if not uploaded_by:
            raise AssetDomainError("AssetDocument.uploaded_by is required")
        return cls(
            id=new_uuid(), asset_id=asset_id, document_type=document_type,
            storage_reference=storage_reference, mime_type=mime_type, size_bytes=size_bytes,
            file_hash=file_hash, uploaded_by=uploaded_by, operation_id=operation_id,
            description=description,
        )
