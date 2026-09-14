import pytest

from ai import retrieval
from ai.generate import _format_precedents
from ai import linking
from ai.linking import _content_link_score, find_linked_offer
from ai.retrieval import Precedent


def _document(document_id: str, type_document: str, paired_id: str | None = None) -> dict:
    return {
        "document_id": document_id,
        "fichier_source": f"source-{document_id}.pdf",
        "type": type_document,
        "categorie": f"{type_document}_service",
        "paired_document_id": paired_id,
    }


def test_confirmed_offer_is_preferred_over_similarity():
    demande = _document("10", "demande", paired_id="30")
    wrong_offer = _document("20", "offre")
    confirmed_offer = _document("30", "offre", paired_id="10")

    assert find_linked_offer(demande, [demande, wrong_offer, confirmed_offer]) is confirmed_offer


def test_retrieval_follows_similar_demande_to_confirmed_offer(monkeypatch):
    new_demande = _document("new", "demande")
    stored_demande = _document("10", "demande", paired_id="30")
    confirmed_offer = _document("30", "offre", paired_id="10")
    unrelated_offer = _document("40", "offre")

    monkeypatch.setattr(
        retrieval,
        "_similarity",
        lambda left, right, vector_a=None: 0.9 if right.get("document_id") == "10" else 0.1,
    )

    precedents = retrieval.find_precedents(
        new_demande,
        k=1,
        documents=[stored_demande, confirmed_offer, unrelated_offer],
    )

    assert precedents[0].offer is confirmed_offer
    assert precedents[0].matched_via == "linked_demande"


def test_retrieval_keeps_semantic_relevance_above_format(monkeypatch):
    new_demande = {**_document("new", "demande"), "format_offre": "simple"}
    simple_offer = {**_document("20", "offre"), "format_offre": "simple"}
    detailed_offer = {
        **_document("30", "offre"),
        "format_offre": "cahier_des_charges",
    }
    monkeypatch.setattr(
        retrieval,
        "_similarity",
        lambda left, right, vector_a=None: 0.72 if right.get("document_id") == "30" else 0.70,
    )

    precedents = retrieval.find_precedents(
        new_demande,
        k=2,
        documents=[simple_offer, detailed_offer],
    )

    assert [item.offer["document_id"] for item in precedents] == ["30", "20"]
    assert precedents[0].ranking_score == pytest.approx(0.72)


def test_retrieval_rejects_weak_precedents(monkeypatch):
    new_demande = _document("new", "demande")
    weak_offer = _document("20", "offre")
    monkeypatch.setattr(retrieval, "_similarity", lambda *args, **kwargs: 0.12)

    assert retrieval.find_precedents(new_demande, documents=[weak_offer]) == []


@pytest.mark.parametrize(
    ("score", "expected_count"),
    [(0.59, 0), (0.60, 1)],
)
def test_retrieval_applies_minimum_similarity_boundary(
    monkeypatch, score, expected_count
):
    new_demande = _document("new", "demande")
    offer = _document("20", "offre")
    monkeypatch.setattr(retrieval, "_similarity", lambda *args, **kwargs: score)

    assert len(retrieval.find_precedents(new_demande, documents=[offer])) == expected_count


def test_precedent_context_contains_historical_tasks_not_client_metadata():
    precedent = Precedent(
        offer={
            "document_id": "4",
            "client": "BTS",
            "objet": "API Gateway",
            "prestations_demandees": ["Configurer les politiques de securite"],
            "lignes": [{"designation": "Deployer la passerelle"}],
            "jours_homme": 20,
        },
        source_demande={
            "prestations_demandees": ["Securiser les API"],
        },
        score=0.8,
        matched_via="linked_demande",
    )

    context = _format_precedents([precedent])

    assert "ID: 4" in context
    assert "Configurer les politiques de securite" in context
    assert "Deployer la passerelle" in context
    assert "Client: BTS" not in context


def test_generic_metadata_does_not_increase_semantic_link_score(monkeypatch):
    monkeypatch.setattr(linking, "_get_embedding", lambda document: document["vector"])
    demande = {
        "vector": [1.0, 0.0],
        "categorie": "securite",
        "systemes_concernes": ["applications internes"],
    }
    matching_metadata = {
        "vector": [0.8, 0.2],
        "categorie": "securite",
        "systemes_concernes": ["applications internes"],
    }
    different_metadata = {
        "vector": [0.8, 0.2],
        "categorie": "reporting",
        "systemes_concernes": ["Autre"],
    }

    assert _content_link_score(demande, matching_metadata) == pytest.approx(
        _content_link_score(demande, different_metadata)
    )
