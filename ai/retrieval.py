"""Find precedent offers through linked demandes and direct semantic matches."""
from dataclasses import dataclass

from .embeddings import cosine_similarity
from .linking import (
    _get_embedding,
    find_linked_offer,
    load_all_documents,
    load_confirmed_evidence_documents,
)
from .telemetry import record_retrieval


MIN_PRECEDENT_SIMILARITY = 0.60


@dataclass
class Precedent:
    offer: dict
    score: float
    matched_via: str  # "linked_demande" or "direct_offer_match"
    source_demande: dict | None = None
    format_match: bool = False

    @property
    def ranking_score(self) -> float:
        """Semantic relevance remains the ranking score."""
        return self.score


def _similarity(a: dict, b: dict, vector_a: list[float] | None = None) -> float:
    """Embedding cosine similarity between two documents.
    Uses linking's _document_text (no categorie field) and linking's
    shared _get_embedding cache, guaranteeing consistency."""
    vec_a = vector_a if vector_a is not None else _get_embedding(a)
    vec_b = _get_embedding(b)
    if vec_a is None or vec_b is None:
        return 0.0
    return cosine_similarity(vec_a, vec_b)


def find_precedents(
    new_demande: dict,
    k: int = 3,
    documents: list[dict] | None = None,
    include_confirmed_evidence: bool = True,
) -> list[Precedent]:
    if documents is None:
        documents = load_all_documents()
    else:
        documents = list(documents)
    if include_confirmed_evidence:
        known_ids = {str(document.get("document_id")) for document in documents}
        documents.extend(
            document for document in load_confirmed_evidence_documents()
            if str(document.get("document_id")) not in known_ids
        )
    demandes = [d for d in documents if d.get("type") == "demande"]
    offers = [d for d in documents if d.get("type") == "offre"]
    query_embedding = _get_embedding(new_demande)

    candidates: dict[str, Precedent] = {}  # keyed by offer document_id, to de-duplicate

    # Step 1 (primary signal): compare against stored demandes, then
    # follow the explicit link to that demande's offer, if any.
    for stored_demande in demandes:
        score = _similarity(new_demande, stored_demande, query_embedding)
        linked_offer = find_linked_offer(stored_demande, documents)
        if linked_offer is None:
            continue
        offer_id = linked_offer.get("document_id")
        existing = candidates.get(offer_id)
        if existing is None or score > existing.score:
            candidates[offer_id] = Precedent(
                offer=linked_offer,
                score=score,
                matched_via="linked_demande",
                source_demande=stored_demande,
            )

    # Step 2 (fallback/supplement): direct demande-vs-offer comparison,
    # for offers that were not reached via a linked demande, or that
    # simply score higher this way.
    for offer in offers:
        score = _similarity(new_demande, offer, query_embedding)
        offer_id = offer.get("document_id")
        existing = candidates.get(offer_id)
        if existing is None or score > existing.score:
            paired_demande = next(
                (
                    demande for demande in demandes
                    if str(demande.get("paired_document_id")) == str(offer_id)
                    or str(offer.get("paired_document_id")) == str(demande.get("document_id"))
                ),
                None,
            )
            candidates[offer_id] = Precedent(
                offer=offer,
                score=score,
                matched_via="direct_offer_match",
                source_demande=paired_demande,
            )

    target_format = new_demande.get("format_offre")
    if target_format in {"simple", "cahier_des_charges"}:
        for candidate in candidates.values():
            if candidate.offer.get("format_offre") == target_format:
                candidate.format_match = True

    relevant = [
        candidate for candidate in candidates.values()
        if candidate.score >= MIN_PRECEDENT_SIMILARITY
    ]
    ranked = sorted(
        relevant,
        key=lambda p: (p.ranking_score, p.format_match),
        reverse=True,
    )
    selected = ranked[:k]
    record_retrieval([candidate.score for candidate in selected])
    return selected
