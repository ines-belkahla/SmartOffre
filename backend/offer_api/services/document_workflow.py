from __future__ import annotations

from pathlib import Path

from offer_api.core.config import Settings
from offer_api.domain.enums import ConversionStatus, ScanStatus
from offer_api.services.antivirus import scan_document
from offer_api.services.artifact_storage import ArtifactStorage
from offer_api.services.document_processing import (
    ConversionUnavailableError,
    convert_docx_to_pdf,
    extract_docx,
)


def process_document(
    offer_id: int,
    version_number: int,
    original_name: str,
    content: bytes,
    settings: Settings,
    scan_required: bool,
) -> dict:
    storage = ArtifactStorage(settings.artifact_storage_root)
    docx_key, docx_hash, docx_size = storage.write(
        offer_id,
        version_number,
        "original.docx",
        content,
    )
    try:
        if scan_required:
            scan_document(
                storage.path(docx_key),
                settings.clamscan_command,
                settings.antivirus_timeout_seconds,
                settings.clamav_database_directory,
            )
        scan_status = ScanStatus.CLEAN if scan_required else ScanStatus.NOT_REQUIRED
    except Exception:
        storage.delete(docx_key)
        raise

    try:
        text, candidate = extract_docx(content)
    except Exception:
        storage.delete(docx_key)
        raise

    result = {
        "original_name": Path(original_name).name,
        "docx_storage_key": docx_key,
        "docx_sha256": docx_hash,
        "docx_size_bytes": docx_size,
        "scan_status": scan_status,
        "conversion_status": ConversionStatus.PENDING,
        "processing_error": None,
        "extracted_text": text,
        "candidate_structure": candidate,
        "pdf_storage_key": None,
        "pdf_sha256": None,
        "pdf_size_bytes": None,
    }
    try:
        pdf = convert_docx_to_pdf(
            storage.path(docx_key),
            settings.soffice_command,
            settings.conversion_timeout_seconds,
            settings.conversion_concurrency,
        )
        try:
            pdf_key, pdf_hash, pdf_size = storage.write(
                offer_id,
                version_number,
                "preview.pdf",
                pdf,
            )
        except Exception:
            storage.delete(docx_key)
            raise
        result.update(
            pdf_storage_key=pdf_key,
            pdf_sha256=pdf_hash,
            pdf_size_bytes=pdf_size,
            conversion_status=ConversionStatus.READY,
        )
    except ConversionUnavailableError as error:
        result.update(
            conversion_status=ConversionStatus.FAILED,
            processing_error=str(error),
        )
    except Exception:
        storage.delete(docx_key)
        raise
    return result
