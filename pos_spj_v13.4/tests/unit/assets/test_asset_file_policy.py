"""SDLC-ASSET-009 (decisión 2026-12-01): fotos JPG/PNG/WEBP/HEIC hasta 10 MB,
documentos PDF/JPG/PNG/DOCX/XLSX hasta 25 MB, configurables por empresa; tipo real
por contenido; sin ejecutables, scripts, macros ni dobles extensiones; SHA-256."""
from __future__ import annotations

import hashlib
import io
import sqlite3
import zipfile

import pytest

from backend.application.assets.authorization import AssetAuthorizationPolicy
from backend.application.assets.document_upload import (
    UploadAssetDocumentUseCase,
    company_file_limits,
)
from backend.domain.assets.entities.asset_document import AssetDocument
from backend.domain.assets.enums import AssetDocumentType
from backend.domain.assets.exceptions import AssetDomainError
from backend.domain.assets.services.asset_file_policy import (
    MB,
    AssetFileKind,
    AssetFileLimits,
    AssetFileRejectedError,
    sniff_file_type,
    verify_asset_file,
)

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 100
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 100
PDF = b"%PDF-1.7\n" + b"\x00" * 100


def _ooxml(main: str, macros: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(main, "<x/>")
        if macros:
            z.writestr(main.split("/")[0] + "/vbaProject.bin", b"\x00")
    return buf.getvalue()


DOCX = _ooxml("word/document.xml")
XLSX = _ooxml("xl/workbook.xml")


@pytest.mark.parametrize("contenido,nombre", [
    (JPG, "foto.jpg"), (JPG, "foto.JPEG"), (PNG, "foto.png"), (WEBP, "foto.webp"),
    (HEIC, "foto.heic")])
def test_photos_accepted_by_real_type(contenido, nombre):
    v = verify_asset_file(contenido, filename=nombre, kind=AssetFileKind.PHOTO)
    assert v.sha256 == hashlib.sha256(contenido).hexdigest()
    assert v.size_bytes == len(contenido)


@pytest.mark.parametrize("contenido,nombre,mime", [
    (PDF, "factura.pdf", "application/pdf"), (JPG, "ticket.jpg", "image/jpeg"),
    (PNG, "plano.png", "image/png"),
    (DOCX, "manual.docx",
     "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    (XLSX, "inventario.xlsx",
     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")])
def test_documents_accepted(contenido, nombre, mime):
    assert verify_asset_file(contenido, filename=nombre,
                             kind=AssetFileKind.DOCUMENT).mime_type == mime


@pytest.mark.parametrize("contenido,nombre,kind", [
    (PDF, "foto.pdf", AssetFileKind.PHOTO),                 # PDF no es foto
    (WEBP, "doc.webp", AssetFileKind.DOCUMENT),             # WEBP no es documento
    (b"MZ\x90\x00" + b"\x00" * 50, "factura.pdf", AssetFileKind.DOCUMENT),  # exe disfrazado
    (PNG, "factura.pdf", AssetFileKind.DOCUMENT),           # extensión ≠ contenido
    (b"#!/bin/sh\nrm -rf x", "script.sh", AssetFileKind.DOCUMENT),
    (b"MZ" + b"\x00" * 50, "setup.exe", AssetFileKind.DOCUMENT),
    (_ooxml("word/document.xml", macros=True), "manual.docm", AssetFileKind.DOCUMENT),
    (_ooxml("word/document.xml", macros=True), "manual.docx", AssetFileKind.DOCUMENT),
    (_ooxml("xl/workbook.xml", macros=True), "datos.xlsm", AssetFileKind.DOCUMENT),
    (PDF, "factura.pdf.exe", AssetFileKind.DOCUMENT),
    (PDF, "factura.exe.pdf", AssetFileKind.DOCUMENT),
    (JPG, "foto.png.jpg", AssetFileKind.PHOTO),
    (PDF, "sin_extension", AssetFileKind.DOCUMENT),
    (b"", "vacio.pdf", AssetFileKind.DOCUMENT),
])
def test_rejected_files(contenido, nombre, kind):
    with pytest.raises(AssetFileRejectedError):
        verify_asset_file(contenido, filename=nombre, kind=kind)


def test_size_limits_per_kind_and_configurable():
    grande = JPG + b"\x00" * (10 * MB)
    with pytest.raises(AssetFileRejectedError, match="10 MB"):
        verify_asset_file(grande, filename="foto.jpg", kind=AssetFileKind.PHOTO)
    # El mismo JPG cabe como documento (25 MB).
    assert verify_asset_file(grande, filename="ticket.jpg", kind=AssetFileKind.DOCUMENT)
    limites = AssetFileLimits(photo_max_bytes=1 * MB, document_types=("pdf",))
    with pytest.raises(AssetFileRejectedError):
        verify_asset_file(JPG + b"\x00" * (2 * MB), filename="f.jpg", kind=AssetFileKind.PHOTO,
                          limits=limites)
    with pytest.raises(AssetFileRejectedError):
        verify_asset_file(DOCX, filename="m.docx", kind=AssetFileKind.DOCUMENT, limits=limites)


def test_configuration_cannot_enable_unsupported_types():
    with pytest.raises(AssetDomainError):
        AssetFileLimits(document_types=("pdf", "exe"))


def test_sniffer_does_not_trust_extension():
    assert sniff_file_type(b"MZ\x90") is None
    assert sniff_file_type(DOCX) == "docx"
    assert sniff_file_type(_ooxml("word/document.xml", macros=True)) is None


def test_entity_enforces_mime_and_size_per_kind():
    sha = "ab" * 32
    with pytest.raises(AssetDomainError):
        AssetDocument.create("a", AssetDocumentType.PHOTO, "ref", "application/pdf", 10, sha,
                             "u", "op")
    with pytest.raises(AssetDomainError):
        AssetDocument.create("a", AssetDocumentType.PHOTO, "ref", "image/jpeg", 11 * MB, sha,
                             "u", "op")
    with pytest.raises(AssetDomainError):
        AssetDocument.create("a", AssetDocumentType.INVOICE, "ref", "application/x-msdownload",
                             10, sha, "u", "op")


class _Storage:
    def __init__(self):
        self.stored = []

    def store(self, content, *, mime_type, filename):
        self.stored.append((mime_type, filename))
        return "ref-1"


def test_upload_hashes_content_and_uses_real_mime():
    almacen = _Storage()
    uc = UploadAssetDocumentUseCase(almacen, AssetAuthorizationPolicy.permissive_for_tests())
    doc = uc.execute(actor_user_id="u1", asset_id="a1", document_type=AssetDocumentType.INVOICE,
                     filename="factura.pdf", content=PDF, operation_id="op-1",
                     limits=AssetFileLimits())
    assert doc.file_hash == hashlib.sha256(PDF).hexdigest()
    assert doc.mime_type == "application/pdf" and doc.storage_reference == "ref-1"
    with pytest.raises(AssetFileRejectedError):
        uc.execute(actor_user_id="u1", asset_id="a1", document_type=AssetDocumentType.PHOTO,
                   filename="x.pdf.exe", content=PDF, operation_id="op-2",
                   limits=AssetFileLimits())
    assert len(almacen.stored) == 1        # lo rechazado nunca se almacena


def test_company_limits_come_from_configuration():
    from migrations import engine

    conn = sqlite3.connect(":memory:")
    engine.up(conn)
    limites = company_file_limits(conn)
    assert limites.photo_max_bytes == 10 * MB and limites.document_max_bytes == 25 * MB
    assert set(limites.photo_types) == {"jpg", "png", "webp", "heic"}
    assert set(limites.document_types) == {"pdf", "jpg", "png", "docx", "xlsx"}
    conn.close()
