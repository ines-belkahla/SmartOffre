from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from ai import cli, extract, generate
from offer_api.api.routes import offers as offers_route
from offer_api.db.models import Demand, GenerationRun, User
from offer_api.domain.enums import UserRole
from offer_api.schemas.offers import GenerateOfferRequest
from offer_api.services import pipeline


def test_generation_receives_database_corpus(monkeypatch) -> None:
    documents = [{"document_id": "db-1", "type": "offre"}]
    captured = {}

    def fake_generate(text, categories, **options):
        captured.update(text=text, categories=categories, options=options)
        return {"status": "clarification_needed"}

    monkeypatch.setattr(cli, "charger_categories", lambda: ["service"])
    monkeypatch.setattr(generate, "generate_offer_from_demande", fake_generate)

    result = pipeline.generate_from_text(
        "Demande client complete", None, documents, "technical"
    )

    assert result["status"] == "clarification_needed"
    assert captured["categories"] == ["service"]
    assert captured["options"]["retrieval_documents"] is documents
    assert captured["options"]["offer_type"] == "technical"


def test_offer_route_loads_retrieval_corpus_from_database(monkeypatch) -> None:
    documents = [{"document_id": "db-1", "type": "offre"}]
    captured = {}

    class Rows:
        def all(self):
            return [SimpleNamespace(payload=document) for document in documents]

    class Database:
        def __init__(self):
            self.instances = {}
            self.next_id = 1

        def add(self, instance):
            if isinstance(instance, (Demand, GenerationRun)):
                instance.id = self.next_id
                self.next_id += 1
                self.instances[(type(instance), instance.id)] = instance

        def flush(self):
            pass

        def commit(self):
            pass

        def rollback(self):
            pass

        def get(self, model, identifier):
            return self.instances.get((model, identifier))

        def scalars(self, _query):
            return Rows()

    def fake_generate(text, format_offer, corpus, offer_type):
        captured.update(
            text=text,
            format_offer=format_offer,
            corpus=corpus,
            offer_type=offer_type,
        )
        return {"status": "clarification_needed", "message": "Precisez le besoin"}

    monkeypatch.setattr(offers_route, "generate_from_text", fake_generate)
    database = Database()
    engineer = User(id=7, role=UserRole.ENGINEER)

    response = offers_route._generate_offer(
        GenerateOfferRequest(demand_text="Une demande client suffisamment detaillee"),
        database,
        engineer,
    )

    assert response.status == "clarification_needed"
    assert captured["corpus"] == documents
    assert captured["offer_type"] == "auto"


def test_historical_upload_returns_payload_without_corpus_file(monkeypatch) -> None:
    captured = {}

    class ExtractedDocument:
        def model_dump(self):
            return {
                "document_id": captured["document_id"],
                "type": "offre",
                "fichier_source": "ignored.pdf",
            }

    def fake_extract(path, document_type, categories, document_id):
        captured.update(
            path=Path(path),
            document_type=document_type,
            categories=categories,
            document_id=document_id,
        )
        assert captured["path"].exists()
        return ExtractedDocument()

    monkeypatch.setattr(cli, "charger_categories", lambda: ["service"])
    monkeypatch.setattr(extract, "extraire_document", fake_extract)

    payload = pipeline.extract_historical_pdf(b"%PDF-1.7", "../history.pdf", "offre")

    UUID(payload["document_id"])
    assert payload["fichier_source"] == "history.pdf"
    assert captured["document_type"] == "offre"
    assert captured["categories"] == ["service"]
    assert not captured["path"].exists()
