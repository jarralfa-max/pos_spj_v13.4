"""Subida de fotos y documentos de activos (SDLC-ASSET-009).

Orquesta: permiso `ACTIVOS.documento.subir` → límites de la empresa (Parámetros
`assets.files.*`) → verificación del archivo por contenido, extensión, tamaño y
SHA-256 (`verify_asset_file`) → almacenamiento por el puerto
`DocumentStorageGatewayPort` (nunca una ruta cruda) → `AssetDocument` con el MIME
real y el hash calculado aquí, no el que diga quien sube.

La persistencia del documento en el registro de activos llega con su repositorio
(no existe todavía tabla de documentos de activos); este servicio devuelve la
entidad lista para guardarse.
"""

from __future__ import annotations

from backend.application.assets.authorization import AssetAuthorizationPolicy
from backend.application.assets.permissions import AssetPermissions
from backend.domain.assets.entities.asset_document import AssetDocument
from backend.domain.assets.enums import AssetDocumentType
from backend.domain.assets.services.asset_file_policy import (
    MB,
    AssetFileKind,
    AssetFileLimits,
    verify_asset_file,
)


def company_file_limits(connection, *, company_id: str | None = None) -> AssetFileLimits:
    """Los límites vigentes para la empresa (omisión: los de la decisión)."""
    from backend.application.settings.configuration_reader import ConfigurationReader
    from backend.domain.settings.enums import ScopeType

    lector = ConfigurationReader(connection)
    contexto = {ScopeType.COMPANY: company_id} if company_id else None

    def valor(clave):
        return lector.get(clave, context=contexto)

    return AssetFileLimits(
        photo_max_bytes=int(valor("assets.files.photo_max_mb")) * MB,
        document_max_bytes=int(valor("assets.files.document_max_mb")) * MB,
        photo_types=tuple(valor("assets.files.photo_types")),
        document_types=tuple(valor("assets.files.document_types")))


class UploadAssetDocumentUseCase:
    def __init__(self, storage_gateway, authorization: AssetAuthorizationPolicy) -> None:
        self._storage = storage_gateway
        self._auth = authorization

    def execute(self, *, actor_user_id: str, asset_id: str, document_type: AssetDocumentType,
                filename: str, content: bytes, operation_id: str,
                limits: AssetFileLimits, description: str = "") -> AssetDocument:
        self._auth.require(actor_user_id, AssetPermissions.DOCUMENT_UPLOAD)
        tipo = AssetDocumentType(document_type)
        clase = AssetFileKind.PHOTO if tipo is AssetDocumentType.PHOTO else AssetFileKind.DOCUMENT
        verificado = verify_asset_file(content, filename=filename, kind=clase, limits=limits)
        referencia = self._storage.store(content, mime_type=verificado.mime_type,
                                         filename=filename)
        return AssetDocument.create(
            asset_id, tipo, referencia, verificado.mime_type, verificado.size_bytes,
            verificado.sha256, actor_user_id, operation_id, description=description,
            limits=limits)


__all__ = ["UploadAssetDocumentUseCase", "company_file_limits"]
