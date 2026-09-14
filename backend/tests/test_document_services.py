from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

from offer_api.services.antivirus import (
    AntivirusUnavailableError,
    InfectedDocumentError,
    scan_document,
)
from offer_api.services.artifact_storage import ArtifactStorage
from offer_api.services.document_processing import (
    ConversionUnavailableError,
    add_word_comments,
    client_document_policy_issues,
    convert_docx_to_pdf,
    extract_docx,
    extract_docx_policy_text,
)
from offer_api.services.uploads import read_validated_docx


def docx_bytes(text: str = "Client: Acme\nMontant: 45 000 EUR") -> bytes:
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def upload(content: bytes, name: str = "offer.docx") -> UploadFile:
    return UploadFile(
        BytesIO(content),
        filename=name,
        headers=Headers({"content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    )


def test_docx_validation_and_extraction() -> None:
    content, name = asyncio.run(read_validated_docx(upload(docx_bytes(), "../unsafe.docx"), 1_000_000, 5_000_000, 1000))
    text, candidate = extract_docx(content)
    assert name == "unsafe.docx"
    assert "Client: Acme" in text
    assert candidate["client"] == "Acme"
    assert candidate["montant"] == "45 000 EUR"


def test_client_document_policy_blocks_internal_data_and_commercial_prices() -> None:
    assert client_document_policy_issues("Montant total : 45 000 EUR", "commercial")
    assert client_document_policy_issues("profile_code: DEV", "technical")
    assert client_document_policy_issues("Charge totale : 12 J/H", "commercial") == []


def test_policy_scan_reads_non_body_word_xml() -> None:
    source = BytesIO(docx_bytes("Charge totale : 12 J/H"))
    output = BytesIO()
    with ZipFile(source) as original, ZipFile(output, "w", ZIP_DEFLATED) as updated:
        for item in original.infolist():
            updated.writestr(item, original.read(item.filename))
        updated.writestr(
            "word/footnotes.xml",
            '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:footnote w:id="1"><w:p><w:r><w:t>Montant 45000 EUR</w:t></w:r></w:p>'
            '</w:footnote></w:footnotes>',
        )

    policy_text = extract_docx_policy_text(output.getvalue())
    assert "Montant 45000 EUR" in policy_text
    assert client_document_policy_issues(policy_text, "commercial")


def test_docx_validation_rejects_invalid_and_embedded_content() -> None:
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(read_validated_docx(upload(b"not a zip"), 100, 1000, 10))
    assert invalid.value.status_code == 422

    package = BytesIO()
    with ZipFile(package, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "types")
        archive.writestr("word/document.xml", "document")
        archive.writestr("word/embeddings/object.bin", "object")
    with pytest.raises(HTTPException, match="objets incorporés"):
        asyncio.run(read_validated_docx(upload(package.getvalue()), 1000, 1000, 10))

    external = BytesIO()
    with ZipFile(external, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "types")
        archive.writestr("word/document.xml", "document")
        archive.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="https://example.com/image.png" TargetMode="External"/>'
            "</Relationships>",
        )
    with pytest.raises(HTTPException, match="relations externes"):
        asyncio.run(read_validated_docx(upload(external.getvalue()), 2000, 2000, 10))


def test_artifact_storage_is_immutable_and_contained(tmp_path: Path) -> None:
    storage = ArtifactStorage(tmp_path)
    key, digest, size = storage.write(4, 2, "offer.docx", b"content")
    assert storage.read(key) == b"content"
    assert len(digest) == 64
    assert size == 7
    assert storage.read_verified(key, digest) == b"content"
    storage.path(key).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="digest"):
        storage.read_verified(key, digest)
    with pytest.raises(ValueError, match="escapes"):
        storage.read("../outside")


def test_antivirus_classifies_results(monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "offer.docx"
    path.write_bytes(b"content")
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess([], 0, "OK", ""))
    scan_document(path, "clamscan", 5)

    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess([], 1, "FOUND", ""))
    with pytest.raises(InfectedDocumentError):
        scan_document(path, "clamscan", 5)

    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess([], 2, "ERROR", ""))
    with pytest.raises(AntivirusUnavailableError):
        scan_document(path, "clamscan", 5)


def test_conversion_validates_generated_pdf(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "offer.docx"
    source.write_bytes(docx_bytes())

    def successful_run(arguments, **_kwargs):
        output = Path(arguments[arguments.index("--outdir") + 1])
        output.joinpath("offer.pdf").write_bytes(b"%PDF-1.7\npreview")
        return subprocess.CompletedProcess(arguments, 0, "", "")

    monkeypatch.setattr(subprocess, "run", successful_run)
    assert convert_docx_to_pdf(source, "soffice", 5, 1).startswith(b"%PDF-")

    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: subprocess.CompletedProcess([], 1, "", "error"))
    with pytest.raises(ConversionUnavailableError):
        convert_docx_to_pdf(source, "soffice", 5, 1)


def test_comments_are_added_to_a_derivative() -> None:
    original = docx_bytes("Commercial terms\nPrice details")
    reviewed = add_word_comments(original, [("Price details", "Verify the price", "Director")])
    assert reviewed != original
    document = Document(BytesIO(reviewed))
    assert len(document.comments) == 1
    assert next(iter(document.comments)).text == "Verify the price"
