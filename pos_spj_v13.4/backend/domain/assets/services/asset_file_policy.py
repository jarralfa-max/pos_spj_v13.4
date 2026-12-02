"""Archivos de activos: qué se acepta y cómo se verifica (SDLC-ASSET-009).

Decisión del responsable (2026-12-01), límites configurables por empresa:

* Fotos: JPG, PNG, WEBP y HEIC, máximo 10 MB.
* Documentos: PDF, JPG, PNG, DOCX y XLSX, máximo 25 MB.
* Se valida el tipo REAL por el contenido (firma del archivo), no sólo la
  extensión, y ambos tienen que coincidir.
* Se rechazan ejecutables, scripts, documentos con macros (.docm, .xlsm…) y
  dobles extensiones («factura.pdf.exe», «foto.jpg.pdf»).
* SHA-256 del contenido al subir.

Puro: sin dependencias de infraestructura.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from enum import Enum

from backend.domain.assets.exceptions import AssetDomainError

MB = 1024 * 1024


class AssetFileKind(str, Enum):
    PHOTO = "PHOTO"
    DOCUMENT = "DOCUMENT"


#: Tipos que el sistema sabe reconocer por contenido → su MIME canónico.
SUPPORTED_TYPES: dict[str, str] = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "heic": "image/heic",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
PHOTO_TYPES_DEFAULT = ("jpg", "png", "webp", "heic")
DOCUMENT_TYPES_DEFAULT = ("pdf", "jpg", "png", "docx", "xlsx")
_EXTENSION_ALIASES = {"jpeg": "jpg", "heif": "heic"}

#: Extensiones que nunca se aceptan (ejecutables, scripts y documentos con macros).
BLOCKED_EXTENSIONS = frozenset({
    "exe", "dll", "com", "scr", "msi", "msp", "bat", "cmd", "ps1", "psm1", "vbs", "vbe", "js",
    "jse", "wsf", "wsh", "hta", "lnk", "jar", "sh", "bash", "py", "pyw", "pl", "rb", "php",
    "cpl", "reg", "apk", "app", "dmg", "iso", "docm", "dotm", "xlsm", "xltm", "xlam", "pptm",
    "potm", "ppam", "ppsm", "sldm",
})
#: Extensiones conocidas: si aparecen ANTES de la última, es doble extensión.
_KNOWN_EXTENSIONS = BLOCKED_EXTENSIONS | set(SUPPORTED_TYPES) | set(_EXTENSION_ALIASES) | {
    "doc", "xls", "ppt", "pptx", "txt", "csv", "zip", "rar", "7z", "gif", "bmp", "tif", "tiff",
    "html", "htm", "svg", "xml", "json",
}
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


class AssetFileRejectedError(AssetDomainError):
    """El archivo no cumple la política de archivos de activos."""


@dataclass(frozen=True)
class AssetFileLimits:
    photo_max_bytes: int = 10 * MB
    document_max_bytes: int = 25 * MB
    photo_types: tuple[str, ...] = PHOTO_TYPES_DEFAULT
    document_types: tuple[str, ...] = DOCUMENT_TYPES_DEFAULT

    def __post_init__(self) -> None:
        for tipo in (*self.photo_types, *self.document_types):
            if tipo not in SUPPORTED_TYPES:
                raise AssetDomainError(f"Tipo de archivo no soportado en la configuración: {tipo}")
        if self.photo_max_bytes <= 0 or self.document_max_bytes <= 0:
            raise AssetDomainError("Los tamaños máximos deben ser positivos")

    def for_kind(self, kind: AssetFileKind) -> tuple[int, tuple[str, ...]]:
        if kind is AssetFileKind.PHOTO:
            return self.photo_max_bytes, self.photo_types
        return self.document_max_bytes, self.document_types


@dataclass(frozen=True)
class VerifiedAssetFile:
    file_type: str
    mime_type: str
    size_bytes: int
    sha256: str
    filename: str


def _zip_names(content: bytes) -> set[str] | None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archivo:
            return {n.lower() for n in archivo.namelist()}
    except (zipfile.BadZipFile, ValueError, OSError):
        return None


def sniff_file_type(content: bytes) -> str | None:
    """El tipo real por la firma del contenido. None si no es ninguno soportado.

    Un DOCX/XLSX con `vbaProject.bin` (macros) NO se reconoce como DOCX/XLSX."""
    if content.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    if len(content) >= 12 and content[4:8] == b"ftyp" and content[8:12] in _HEIC_BRANDS:
        return "heic"
    if content.startswith(b"%PDF-"):
        return "pdf"
    if content.startswith(b"PK\x03\x04"):
        nombres = _zip_names(content)
        if not nombres or "[content_types].xml" not in nombres:
            return None
        if any(n.endswith("vbaproject.bin") for n in nombres):
            return None
        if "word/document.xml" in nombres:
            return "docx"
        if "xl/workbook.xml" in nombres:
            return "xlsx"
    return None


def _extension(filename: str) -> tuple[str, list[str]]:
    nombre = (filename or "").strip().replace("\\", "/").rsplit("/", 1)[-1].lower()
    partes = [p for p in nombre.split(".")[1:] if p]
    if not partes:
        raise AssetFileRejectedError("El archivo no tiene extensión")
    return partes[-1].strip(), partes


def verify_asset_file(content: bytes, *, filename: str, kind: AssetFileKind,
                      limits: AssetFileLimits | None = None) -> VerifiedAssetFile:
    limites = limits or AssetFileLimits()
    maximo, permitidos = limites.for_kind(kind)
    if not content:
        raise AssetFileRejectedError("El archivo está vacío")
    if len(content) > maximo:
        raise AssetFileRejectedError(
            f"El archivo pesa {len(content)} bytes; el máximo es {maximo // MB} MB")
    extension, partes = _extension(filename)
    if any(p in BLOCKED_EXTENSIONS for p in partes):
        raise AssetFileRejectedError(f"Tipo de archivo bloqueado: .{extension}")
    if len(partes) > 1 and any(p in _KNOWN_EXTENSIONS for p in partes[:-1]):
        raise AssetFileRejectedError("No se aceptan archivos con doble extensión")
    extension = _EXTENSION_ALIASES.get(extension, extension)
    if extension not in permitidos:
        raise AssetFileRejectedError(
            f"Tipo .{extension} no permitido para {kind.value.lower()}: "
            f"{', '.join(permitidos)}")
    real = sniff_file_type(content)
    if real is None:
        raise AssetFileRejectedError("El contenido no corresponde a un tipo de archivo permitido")
    if real != extension:
        raise AssetFileRejectedError(
            f"El contenido es {real.upper()} pero la extensión dice .{extension}")
    return VerifiedAssetFile(file_type=real, mime_type=SUPPORTED_TYPES[real],
                             size_bytes=len(content),
                             sha256=hashlib.sha256(content).hexdigest(),
                             filename=filename)


__all__ = [
    "AssetFileKind", "AssetFileLimits", "AssetFileRejectedError", "BLOCKED_EXTENSIONS",
    "DOCUMENT_TYPES_DEFAULT", "MB", "PHOTO_TYPES_DEFAULT", "SUPPORTED_TYPES",
    "VerifiedAssetFile", "sniff_file_type", "verify_asset_file",
]
