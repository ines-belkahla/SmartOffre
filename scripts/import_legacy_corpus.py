"""Import the existing processed JSON corpus through the configured SQLAlchemy database."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from offer_api.db.models import KnowledgeDocument
from ai.evidence_schemas import EvidenceDocument

def load_documents(source: Path) -> list[dict]:
    documents = []
    for path in sorted(source.glob("*.json"), key=lambda item: int(item.stem)):
        with path.open(encoding="utf-8-sig") as file:
            document = json.load(file)
        required = {"document_id", "fichier_source", "type", "categorie"}
        missing = required.difference(document)
        if missing:
            raise ValueError(f"{path}: missing fields: {', '.join(sorted(missing))}")
        if document["type"] not in {"demande", "offre"}:
            raise ValueError(f"{path}: unsupported type {document['type']!r}")
        documents.append(document)
    return documents


def load_evidence_documents(source: Path) -> list[EvidenceDocument]:
    if not source.exists():
        return []
    return [
        EvidenceDocument.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(source.glob("*.json"))
    ]


def upsert_documents(session: Session, documents: list[dict]) -> tuple[int, int]:
    inserted = 0
    updated = 0
    for document in documents:
        legacy_id = str(document["document_id"])
        existing = session.scalar(
            select(KnowledgeDocument).where(KnowledgeDocument.legacy_document_id == legacy_id)
        )
        values = {
            "document_type": document["type"],
            "source_file_name": document["fichier_source"],
            "client": document.get("client"),
            "category": document["categorie"],
            "payload": document,
        }
        if existing is None:
            session.add(KnowledgeDocument(legacy_document_id=legacy_id, **values))
            inserted += 1
        else:
            for field, value in values.items():
                setattr(existing, field, value)
            updated += 1
    session.commit()
    return inserted, updated


def upsert_evidence_documents(
    session: Session,
    documents: list[EvidenceDocument],
) -> tuple[int, int]:
    inserted = 0
    updated = 0
    for document in documents:
        legacy_id = f"evidence:{document.source.source_sha256}"
        existing = session.scalar(
            select(KnowledgeDocument).where(KnowledgeDocument.legacy_document_id == legacy_id)
        )
        payload = document.model_dump(mode="json")
        values = {
            "document_type": document.payload.document_role,
            "source_file_name": document.source.source_file_name,
            "client": document.payload.client,
            "category": document.payload.document_role,
            "payload": payload,
            "source_sha256": document.source.source_sha256,
            "extraction_version": document.schema_version,
        }
        if existing is None:
            session.add(KnowledgeDocument(
                legacy_document_id=legacy_id,
                review_status=document.review_status,
                reviewed_payload=(
                    payload if document.review_status == "confirmed" else None
                ),
                feedback_note=document.feedback_note,
                **values,
            ))
            inserted += 1
            continue
        for field, value in values.items():
            setattr(existing, field, value)
        if existing.review_status == "candidate":
            existing.feedback_note = document.feedback_note
        updated += 1
    session.commit()
    return inserted, updated


def import_documents(database_url: str, documents: list[dict]) -> tuple[int, int]:
    options = {"pool_pre_ping": True}
    if database_url.startswith("oracle"):
        options["max_identifier_length"] = 30
    engine = create_engine(database_url, **options)
    with Session(engine) as session:
        return upsert_documents(session, documents)


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    load_dotenv(repo_root / ".env")
    load_dotenv(repo_root / "backend" / ".env")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "processed",
        help="Directory containing processed JSON documents",
    )
    parser.add_argument(
        "--evidence-source",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "evidence",
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("OFFER_APP_DATABASE_URL", ""),
    )
    args = parser.parse_args()
    if not args.database_url:
        parser.error(
            "Database URL required. Set OFFER_APP_DATABASE_URL in backend/.env "
            "or pass --database-url on the command line."
        )
    documents = load_documents(args.source)
    evidence_documents = load_evidence_documents(args.evidence_source)
    options = {"pool_pre_ping": True}
    if args.database_url.startswith("oracle"):
        options["max_identifier_length"] = 30
    engine = create_engine(args.database_url, **options)
    with Session(engine) as session:
        inserted, updated = upsert_documents(session, documents)
        evidence_inserted, evidence_updated = upsert_evidence_documents(
            session, evidence_documents
        )
    print(
        f"Imported {len(documents)} legacy documents: {inserted} inserted, {updated} updated; "
        f"{len(evidence_documents)} evidence documents: {evidence_inserted} inserted, "
        f"{evidence_updated} updated."
    )


if __name__ == "__main__":
    main()
