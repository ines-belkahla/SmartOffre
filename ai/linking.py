"""Load the corpus and link demandes to offers by pair ID, reference, or meaning."""
import json
from pathlib import Path

from .embeddings import cosine_similarity, embed_text
from .evidence_schemas import EvidenceDocument
from .offer_format import classify_offer_format
from .paths import EVIDENCE_DIR, PROCESSED_DIR

DOCUMENTS_DIR = PROCESSED_DIR

_CONTENT_LINK_THRESHOLD = 0.60

# In-process cache: without this, comparing every demande against every
# offer (as test_linking.py does) would re-embed the same offer once per
# demande instead of once total.
_EMBEDDING_CACHE: dict[str, list[float] | None] = {}


def _document_text(doc: dict) -> str:
    """Combines the fields most indicative of what a document is
    actually about into one string for embedding."""
    parts = [
        doc.get("objet") or "",
        " ".join(doc.get("systemes_concernes") or []),
        " ".join(doc.get("solutions_cibles") or []),
        " ".join(doc.get("prestations_demandees") or []),
        doc.get("contenu") or "",
    ]
    return " ".join(p for p in parts if p)


def _get_embedding(doc: dict) -> list[float] | None:
    doc_id = doc.get("document_id")
    # New demandes are not persisted yet and therefore have no stable ID.
    # Caching them under None would make every later demande reuse the first
    # demande's embedding for the lifetime of the application process.
    if doc_id is None:
        return embed_text(_document_text(doc))
    if doc_id in _EMBEDDING_CACHE:
        return _EMBEDDING_CACHE[doc_id]
    vector = embed_text(_document_text(doc))
    _EMBEDDING_CACHE[doc_id] = vector
    return vector


def _content_link_score(demande: dict, offre: dict) -> float:
    """Semantic score only; generic metadata must not rescue a weak match."""
    vec_demande = _get_embedding(demande)
    vec_offre = _get_embedding(offre)
    if vec_demande is None or vec_offre is None:
        return 0.0

    return cosine_similarity(vec_demande, vec_offre)


def load_all_documents() -> list[dict]:
    documents = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(DOCUMENTS_DIR.glob("*.json"))
    ]
    for document in documents:
        if document.get("format_offre") not in {"simple", "cahier_des_charges"}:
            document["format_offre"], document["format_offre_signals"] = (
                classify_offer_format(_document_text(document), document)
            )
    return documents


def _evidence_text(payload: dict) -> str:
    parts: list[str] = []
    for key in (
        "title", "domain", "product", "proposed_scope", "requirements", "actions",
        "delivered_items", "authorized_items", "processes", "rules", "unresolved_items",
    ):
        value = payload.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    parts.extend(
                        str(item[field]) for field in (
                            "text", "designation", "name", "rule", "expected_result"
                        ) if item.get(field)
                    )
    return " ".join(parts)


def evidence_to_retrieval_document(document: EvidenceDocument) -> dict | None:
    payload_model = document.effective_payload
    if payload_model is None:
        return None
    payload = payload_model.model_dump(mode="json")
    role = payload["document_role"]
    effort_items = payload.get("efforts") or []
    allowed_efforts = {
        "commercial_accepted", "effective_snapshot", "actual_final", "commercial_proposed"
    }
    effort = next(
        (
            item["jours_homme"] for effort_type in (
                "actual_final", "commercial_accepted", "commercial_proposed", "effective_snapshot"
            )
            for item in effort_items
            if item.get("effort_type") == effort_type
        ),
        payload.get("accepted_jh") or payload.get("delivered_jh"),
    )
    can_influence_effort = role in {
        "offre", "maintenance_evolutive", "specification_interne",
        "ordre_implementation", "bon_commande",
    } and (
        any(item.get("effort_type") in allowed_efforts for item in effort_items)
        or payload.get("accepted_jh") is not None
    )
    return {
        "document_id": f"evidence:{document.source.source_sha256}",
        "fichier_source": document.source.source_file_name,
        "type": "demande" if role == "demande" else "offre",
        "categorie": role,
        "format_offre": "indetermine",
        "client": payload.get("client"),
        "date": payload.get("date"),
        "objet": payload.get("title"),
        "prestations_demandees": [],
        "contenu": _evidence_text(payload),
        "jours_homme": effort,
        "evidence_role": role,
        "evidence_permissions": {
            "can_influence_scope": role not in {"bon_livraison"},
            "can_influence_decomposition": role in {
                "offre", "maintenance_evolutive", "specification_interne",
                "business_process_reference", "email",
            },
            "can_influence_effort": can_influence_effort,
            "can_prove_delivery": role == "bon_livraison" or any(
                event.get("event_type") == "delivered"
                for event in payload.get("lifecycle_events") or []
            ),
        },
        "evidence_payload": payload,
        "evidence_status": "confirmed",
    }


def load_confirmed_evidence_documents(directory: Path = EVIDENCE_DIR) -> list[dict]:
    documents: list[dict] = []
    if not directory.exists():
        return documents
    for path in sorted(directory.glob("*.json")):
        try:
            evidence = EvidenceDocument.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        retrieval_document = evidence_to_retrieval_document(evidence)
        if retrieval_document is not None:
            documents.append(retrieval_document)
    return documents


def find_linked_offer(demande: dict, documents: list[dict] | None = None) -> dict | None:
    if documents is None:
        documents = load_all_documents()

    demande_ref = demande.get("reference")
    paired_id = demande.get("paired_document_id")
    candidates: list[tuple[dict, float]] = []

    if paired_id:
        for doc in documents:
            if str(doc.get("document_id")) == str(paired_id) and doc.get("type") == "offre":
                return doc

    for doc in documents:
        if doc.get("type") != "offre":
            continue

        if demande_ref and demande_ref in (doc.get("references_anterieures") or []):
            return doc

        score = _content_link_score(demande, doc)
        candidates.append((doc, score))

    if not candidates:
        return None

    candidates.sort(key=lambda x: x[1], reverse=True)
    best_doc, best_score = candidates[0]
    return best_doc if best_score >= _CONTENT_LINK_THRESHOLD else None
