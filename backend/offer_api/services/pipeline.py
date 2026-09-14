from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

PROMPT_VERSION = "offer-generation-v10-offer-types"
def generate_from_text(
    text: str,
    format_offer: str | None,
    retrieval_documents: list[dict] | None = None,
    offer_type: str = "auto",
) -> dict:
    from ai.cli import charger_categories
    from ai.generate import generate_offer_from_demande

    return generate_offer_from_demande(
        text,
        charger_categories(),
        format_offre=format_offer,
        retrieval_documents=retrieval_documents,
        offer_type=offer_type,
    )


def generation_metadata() -> dict[str, str]:
    """Read model constants lazily so API startup does not require AI dependencies."""
    text_model = os.getenv("OLLAMA_TEXT_MODEL", "qwen2.5:7b")
    vision_model = os.getenv("OLLAMA_VISION_MODEL", "qwen2.5vl:7b")
    embedding_model = os.getenv("OLLAMA_EMBEDDING_MODEL", "qwen3-embedding:0.6b")
    try:
        from ai.embeddings import EMBEDDING_MODEL
        from ai.llm_client import TEXT_MODEL, VISION_MODEL

        text_model, vision_model, embedding_model = TEXT_MODEL, VISION_MODEL, EMBEDDING_MODEL
    except Exception:
        pass
    return {
        "text_model": text_model,
        "vision_model": vision_model,
        "embedding_model": embedding_model,
        "prompt_version": PROMPT_VERSION,
    }


def extract_demand_pdf(content: bytes, name: str) -> str:
    from ai.ingestion import extraire_texte
    from ai.uploads import temporary_uploaded_pdf

    with temporary_uploaded_pdf(content, name) as path:
        return extraire_texte(path)


def render_offer_pdf(
    title: str,
    content: str,
    is_draft: bool,
    reference: str = ".............",
    date_text: str = "",
    client: str | None = None,
) -> bytes:
    from ai.pdf_export import texte_vers_pdf

    return texte_vers_pdf(
        title,
        content,
        reference=reference,
        date_text=date_text,
        client=client,
    )


def render_offer_word(
    title: str,
    content: str,
    is_draft: bool,
    offer_type: str = "commercial",
) -> bytes:
    from ai.word_export import texte_vers_word

    return texte_vers_word(title, content, offer_type=offer_type)


def clean_offer_content(content: str) -> str:
    from ai.offer_structure import sanitize_offer_content

    return sanitize_offer_content(content)


def clean_offer_title(title: str) -> str:
    from ai.offer_structure import sanitize_offer_title

    return sanitize_offer_title(title)


def render_public_offer_structure(structure: dict) -> str:
    """Rebuild client content from whitelisted structured fields only."""
    from ai.offer_structure import HierarchicalOffer, render_offer

    offer = HierarchicalOffer.model_validate(structure)
    return render_offer(
        offer,
        detailed=offer.resolved_offer_type == "technical",
    )


class RevisionNotAppliedError(Exception):
    """A model revision plan was valid JSON but could not be applied safely."""


def revise_structure(
    structure: dict, instruction: str, demand: dict, source_text: str
) -> tuple[dict, str, dict]:
    from ai.generate import RevisionApplicationError, revise_offer

    try:
        return revise_offer(structure, instruction, demand, source_text)
    except RevisionApplicationError as error:
        raise RevisionNotAppliedError(str(error)) from error


def validate_revision(
    content: str, demand: dict, structure: dict, coverage: dict
) -> dict:
    from ai.quality import validate_draft

    return validate_draft(content, demand, structure, coverage)


def extract_historical_pdf(content: bytes, name: str, document_type: str) -> dict:
    from ai.cli import charger_categories
    from ai.extract import extraire_document
    from ai.uploads import temporary_uploaded_pdf

    with temporary_uploaded_pdf(content, name) as path:
        document = extraire_document(
            path,
            document_type,
            charger_categories(),
            document_id=str(uuid4()),
        )
    payload = document.model_dump()
    payload["fichier_source"] = Path(name).name
    return payload


def prepare_knowledge_for_retrieval(
    payload: dict,
    reviewed_payload: dict | None = None,
) -> dict | None:
    """Project confirmed evidence into the existing retrieval contract."""
    effective = reviewed_payload or payload
    if not isinstance(effective, dict) or effective.get("schema_version") != "1":
        return effective
    from ai.evidence_schemas import EvidenceDocument
    from ai.linking import evidence_to_retrieval_document

    evidence = EvidenceDocument.model_validate(effective).model_copy(update={
        "review_status": "confirmed",
    })
    return evidence_to_retrieval_document(evidence)
