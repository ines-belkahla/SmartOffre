"""Extract and normalize demandes and offres from text or PDF files."""
import json
from difflib import SequenceMatcher
import re
import unicodedata
import uuid
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field, create_model

from .evidence_schemas import (
    BusinessReferenceEvidence,
    DeliveryNoteEvidence,
    DemandeEvidence,
    DocumentRole,
    EmailEvidence,
    EvidenceDocument,
    EvidenceExtraction,
    EvidencePayload,
    MaintenanceEvidence,
    OfferEvidence,
    OrderEvidence,
    RoleClassification,
    SpecificationEvidence,
    UnknownEvidence,
)
from .ingestion import extraire_blocs, extraire_document_source, extraire_texte
from .llm_client import auditer_extraction, extraire_json, generer_modele_structure
from .offer_format import classify_offer_format
from .schemas import Document

CHUNK_SIZE = 3500       # characters per chunk
CHUNK_OVERLAP = 500     # overlap between consecutive chunks
EVIDENCE_CHUNK_SIZE = 9000

_ROLE_PAYLOAD_TYPES: dict[str, type[BaseModel]] = {
    "demande": DemandeEvidence,
    "offre": OfferEvidence,
    "maintenance_evolutive": MaintenanceEvidence,
    "bon_livraison": DeliveryNoteEvidence,
    "specification_interne": SpecificationEvidence,
    "business_process_reference": BusinessReferenceEvidence,
    "ordre_implementation": OrderEvidence,
    "bon_commande": OrderEvidence,
    "email": EmailEvidence,
    "unknown": UnknownEvidence,
}

def _chunk_text(text: str) -> list[str]:
    """Split text into overlapping chunks, preferring paragraph boundaries."""
    if len(text) <= CHUNK_SIZE:
        return [text]
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + CHUNK_SIZE // 2, end)
            if boundary > start:
                end = boundary + 1
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def _render_source_blocks(blocks) -> str:
    return "\n\n".join(f"[SOURCE {block.block_id}]\n{block.text}" for block in blocks)


def _chunk_source_blocks(blocks) -> list[list]:
    chunks: list[list] = []
    current: list = []
    current_size = 0
    for block in blocks:
        block_size = len(block.text) + len(block.block_id) + 16
        if current and current_size + block_size > EVIDENCE_CHUNK_SIZE:
            chunks.append(current)
            current = []
            current_size = 0
        current.append(block)
        current_size += block_size
    if current:
        chunks.append(current)
    return chunks


def _role_hint(path: Path) -> str:
    parent = path.parent.name.casefold()
    return {
        "demandes": "demande",
        "offres": "offre",
        "maintenance_evolutive": "maintenance_evolutive",
        "bons_livraison": "bon_livraison",
    }.get(parent, "unknown")


def classify_evidence_role(
    path: Path,
    blocks,
    generate_model: Callable = generer_modele_structure,
) -> RoleClassification:
    text = _render_source_blocks(blocks)[:12000]
    prompt = (
        f"Folder hint (not authoritative): {_role_hint(path)}\n\n{text}"
    )
    system_prompt = """Classify one French business document by its actual content. Return a role, confidence, and short source-backed signals. A demande requests future work. An offre proposes scope, effort, prices, or terms. Maintenance evolutive describes or authorizes an enhancement. A bon de livraison confirms delivered items. A specification interne details implementation actions/resources. A business process reference describes reusable workflows and rules without requesting one intervention. An ordre implementation authorizes work; a bon commande confirms an order. An email is correspondence when no more specific role dominates. Use unknown for conflicting or insufficient evidence. The folder and filename are hints only."""
    return generate_model(
        prompt,
        system_prompt,
        RoleClassification,
        num_ctx=16384,
        num_predict=700,
        retry_num_predict=1200,
        temperature=0,
    )


def _extraction_model(role: str) -> type[BaseModel]:
    payload_type = _ROLE_PAYLOAD_TYPES[role]
    return create_model(
        f"{payload_type.__name__}Extraction",
        payload=(payload_type, ...),
        extraction_issues=(list[str], Field(default_factory=list)),
    )


def _merge_evidence_payload(destination: dict, source: dict, issues: list[str]) -> None:
    for key, value in source.items():
        if key == "document_role":
            destination[key] = value
        elif isinstance(value, list):
            current = destination.setdefault(key, [])
            known = {json.dumps(item, ensure_ascii=False, sort_keys=True) for item in current}
            for item in value:
                marker = json.dumps(item, ensure_ascii=False, sort_keys=True)
                if marker not in known:
                    current.append(item)
                    known.add(marker)
        elif value is not None and destination.get(key) is None:
            destination[key] = value
        elif value is not None and destination.get(key) not in (None, value):
            issues.append(f"Conflicting extracted values for {key}")


def _sanitize_source_refs(value, valid_refs: set[str], issues: list[str]):
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if key == "source_refs" and isinstance(item, list):
                normalized = []
                for reference in item:
                    candidate = str(reference).strip().strip("[]")
                    if candidate.upper().startswith("SOURCE "):
                        candidate = candidate[7:].strip()
                    if candidate not in normalized:
                        normalized.append(candidate)
                invalid = [reference for reference in normalized if reference not in valid_refs]
                if invalid:
                    issues.append("Invalid source references removed: " + ", ".join(invalid))
                cleaned[key] = [reference for reference in normalized if reference in valid_refs]
            else:
                cleaned[key] = _sanitize_source_refs(item, valid_refs, issues)
        return cleaned
    if isinstance(value, list):
        return [_sanitize_source_refs(item, valid_refs, issues) for item in value]
    return value


def _lookup_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(
        re.sub(r"[^a-z0-9]+", " ", normalized.encode("ascii", "ignore").decode("ascii")).split()
    )


def _backfill_exact_source_refs(payload: dict, blocks) -> None:
    searchable = [(block.block_id, block.kind, _lookup_text(block.text)) for block in blocks]
    for group in (
        "identifiers", "requirements", "actions", "resources", "delivered_items",
        "authorized_items", "processes", "rules", "unresolved_items",
    ):
        for item in payload.get(group) or []:
            if item.get("source_refs"):
                continue
            value = next(
                (item.get(field) for field in ("value", "label", "text", "designation", "name", "rule") if item.get(field)),
                None,
            )
            needle = _lookup_text(str(value or ""))
            if len(needle) < 4:
                continue
            preferred = (
                [item for item in searchable if item[1] == "table_row"]
                if group == "resources" else searchable
            )
            match = next((block_id for block_id, _kind, text in preferred if needle in text), None)
            if match is None and group == "resources":
                ranked = sorted(
                    (
                        SequenceMatcher(None, needle, text).ratio(),
                        block_id,
                    )
                    for block_id, kind, text in searchable
                    if kind == "table_row"
                )
                if ranked and ranked[-1][0] >= 0.75:
                    match = ranked[-1][1]
            if match:
                item["source_refs"] = [match]
    effort_labels = {
        "technical_planned": ("charge reel", "charge technique"),
        "commercial_proposed": ("charge commerciale",),
        "commercial_accepted": ("charge commerciale",),
        "effective_snapshot": ("charge j h effective", "charge effective"),
        "actual_final": ("charge finale", "charge reelle finale"),
    }
    for item in payload.get("efforts") or []:
        if item.get("source_refs"):
            continue
        amount = str(item.get("jours_homme", "")).replace(".0", "")
        labels = effort_labels.get(item.get("effort_type"), ())
        match = next(
            (
                block_id for block_id, _kind, text in searchable
                if any(label in text for label in labels) and amount in text
            ),
            None,
        )
        if match:
            item["source_refs"] = [match]


def _normalize_effort_evidence(payload: dict) -> list[str]:
    efforts = payload.get("efforts") or []
    totals: dict[str, float] = {}
    for item in efforts:
        effort_type = item.get("effort_type")
        if effort_type and item.get("jours_homme") is not None:
            totals[effort_type] = totals.get(effort_type, 0) + float(item["jours_homme"])
    technical = totals.get("technical_planned")
    prestation = totals.get("prestation")
    commercial = totals.get("commercial_proposed", totals.get("commercial_accepted"))
    issues = []
    accepted_events = {
        event.get("event_type") for event in payload.get("lifecycle_events") or []
    }
    if totals.get("commercial_accepted") is not None and not accepted_events.intersection({
        "accepted", "implementation_authorized", "started", "partially_completed", "delivered"
    }):
        for item in efforts:
            if item.get("effort_type") == "commercial_accepted":
                item["effort_type"] = "commercial_proposed"
        totals["commercial_proposed"] = totals.pop("commercial_accepted")
        issues.append("Commercial effort was reclassified as proposed because no acceptance evidence was found")
    if technical is not None and prestation is None and commercial is not None:
        if commercial >= technical:
            source_refs = list(dict.fromkeys(
                reference
                for item in efforts
                if item.get("effort_type") in {
                    "technical_planned", "commercial_proposed", "commercial_accepted"
                }
                for reference in item.get("source_refs") or []
            ))
            efforts.append({
                "source_refs": source_refs,
                "confidence": "medium",
                "effort_type": "prestation",
                "jours_homme": commercial - technical,
                "breakdown_known": False,
            })
            totals["prestation"] = commercial - technical
            prestation = totals["prestation"]
            issues.append("Prestation effort was derived from commercial minus technical effort; breakdown is unknown")
        else:
            issues.append("Commercial effort is lower than technical effort")
    if technical is not None and prestation is not None and commercial is not None:
        if abs((technical + prestation) - commercial) > 0.01:
            issues.append("Commercial effort does not equal technical effort plus prestations")
    return issues


def _normalize_explicit_request_nature(payload: dict, blocks) -> None:
    if payload.get("document_role") != "demande":
        return
    source = _lookup_text(" ".join(block.text for block in blocks[:12]))
    if any(phrase in source for phrase in (
        "demande d amelioration", "demande d ameliorations",
        "demande damelioration", "demande dameliorations",
    )):
        payload["request_nature"] = "enhancement"


def _remove_action_like_systems(payload: dict) -> list[str]:
    systems = payload.get("systems")
    if not isinstance(systems, list):
        return []
    action_prefixes = (
        "creation ", "modification ", "ajout ", "mise a jour ", "migration ",
    )
    retained = []
    removed = []
    for system in systems:
        normalized = _lookup_text(str(system))
        if len(str(system)) > 80 or normalized.startswith(action_prefixes):
            removed.append(str(system))
        elif system not in retained:
            retained.append(system)
    payload["systems"] = retained
    return ["Action-like values removed from systems: " + "; ".join(removed)] if removed else []


def _number(value: str) -> float | None:
    try:
        return float(value.strip().replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _add_deterministic_actions_and_resources(payload: dict, blocks) -> None:
    if payload.get("document_role") not in {
        "demande", "maintenance_evolutive", "specification_interne", "email"
    }:
        return
    actions = payload.setdefault("actions", [])
    action_prefixes = (
        "mise a jour ", "creation ", "creer ", "modification ", "modifier ",
        "ajouter ", "migration ", "migrer ", "packager ", "mise en place ",
        "envoyer ", "tester ",
    )
    for block in blocks:
        if block.kind != "paragraph":
            continue
        normalized = _lookup_text(block.text).lstrip("0123456789 ")
        if not normalized.startswith(action_prefixes):
            continue
        if any(
            SequenceMatcher(None, normalized, _lookup_text(item["designation"])).ratio() >= 0.76
            for item in actions
        ):
            continue
        actions.append({
            "source_refs": [block.block_id],
            "confidence": "high",
            "designation": block.text,
            "expected_result": None,
        })

    resources = payload.setdefault("resources", [])
    by_label = {_lookup_text(item["label"]): item for item in resources}
    for block in blocks:
        if block.kind != "table_row":
            continue
        cells = [cell.strip() for cell in block.text.split("\t")]
        if len(cells) < 4 or _lookup_text(cells[0]) in {"type", "total"}:
            continue
        quantity, planned, effective = map(_number, cells[1:4])
        if not any(value and value > 0 for value in (quantity, planned, effective)):
            continue
        key = _lookup_text(cells[0])
        existing = by_label.get(key)
        values = {
            "source_refs": [block.block_id],
            "confidence": "high",
            "label": cells[0],
            "quantity": quantity,
            "planned_jh": planned,
            "effective_jh": effective,
        }
        if existing is None:
            resources.append(values)
            by_label[key] = values
        else:
            existing.update(values)


def extract_evidence_document(
    path: Path,
    generate_model: Callable = generer_modele_structure,
) -> EvidenceDocument:
    """Extract a reviewable candidate; model output can never confirm itself."""
    source = extraire_document_source(path)
    classification = classify_evidence_role(path, source.blocks, generate_model)
    model_type = _extraction_model(classification.role)
    payload: dict = {}
    issues: list[str] = []
    system_prompt = f"""Extract exhaustive, source-grounded evidence from this French {classification.role} document. Preserve every explicit identifier, requirement, action, resource row, J/H value, lifecycle event, process, rule, and unresolved item supported by the selected role schema. Keep technical, prestation, commercial, accepted, effective snapshot, and final actual effort distinct. Every observation must cite one or more exact SOURCE block IDs. Never infer a missing lifecycle stage, completion, effort value, profile, prestation name, or relationship. Highlighted or incomplete content is unresolved unless the text confirms otherwise. Return structured JSON only, with payload.document_role exactly {classification.role!r}."""
    for chunk in _chunk_source_blocks(source.blocks):
        result = generate_model(
            _render_source_blocks(chunk),
            system_prompt,
            model_type,
            num_ctx=16384,
            num_predict=4200,
            retry_num_predict=6000,
            temperature=0,
        )
        raw = result.model_dump()
        _merge_evidence_payload(payload, raw["payload"], issues)
        issues.extend(raw.get("extraction_issues") or [])
    valid_refs = {block.block_id for block in source.blocks}
    payload = _sanitize_source_refs(payload, valid_refs, issues)
    _add_deterministic_actions_and_resources(payload, source.blocks)
    _backfill_exact_source_refs(payload, source.blocks)
    _normalize_explicit_request_nature(payload, source.blocks)
    issues.extend(_remove_action_like_systems(payload))
    issues.extend(_normalize_effort_evidence(payload))
    extraction = EvidenceExtraction.model_validate({
        "payload": payload,
        "extraction_issues": list(dict.fromkeys(issues)),
    })
    return EvidenceDocument(
        source=source,
        role_classification=classification,
        payload=extraction.payload,
        review_status="candidate",
        reviewed_payload=None,
        extraction_issues=extraction.extraction_issues,
    )


def apply_evidence_feedback(
    document: EvidenceDocument,
    status: str,
    note: str | None = None,
    corrected_payload: EvidencePayload | None = None,
) -> EvidenceDocument:
    """Create an auditable reviewed view while preserving machine extraction."""
    if status not in {"confirmed", "rejected"}:
        raise ValueError("status must be confirmed or rejected")
    if status == "rejected" and corrected_payload is not None:
        raise ValueError("rejected evidence cannot have a reviewed payload")
    return document.model_copy(update={
        "review_status": status,
        "reviewed_payload": corrected_payload if status == "confirmed" else None,
        "feedback_note": note.strip() if note and note.strip() else None,
    })


def extraire_demande_structuree(text: str, categories_connues: list[str]) -> dict:
    """Extract a demande without making evidence compete for output tokens."""
    schema = Document.model_json_schema()
    chunks = _chunk_text(text)
    if len(chunks) == 1:
        result = extraire_json(text, schema, "demande", categories_connues)
    else:
        result = {}
        for chunk in chunks:
            _merge_raw(
                result,
                extraire_json(chunk, schema, "demande", categories_connues),
            )
    audit = auditer_extraction(text, result, "demande")
    appliquer_audit(result, audit, text)
    result["format_offre"], result["format_offre_signals"] = classify_offer_format(
        text, result
    )
    return result


def _merge_raw(dest: dict, src: dict) -> None:
    """Merge src fields into dest, using the rules below.

    - Single-value (client, date, reference, objet, categorie): first
      non-null wins.
    - Lists (systemes_concernes, prestations_demandees,
      references_anterieures, lignes): union of both.
    - contenu: concatenate (non-empty chunks appended).
    - Financial totals (montant_ht, montant_ttc, jours_homme): last
      non-null wins (pricing is usually on the last pages).
    """
    # Single-value fields: first non-null wins
    for field in ("client", "date", "reference", "objet", "categorie"):
        if dest.get(field) is None and src.get(field) is not None:
            dest[field] = src[field]

    # A long demande is valid when at least one chunk contains an
    # identifiable need. Preserve a reason only while every chunk is invalid.
    if src.get("valide") is True:
        dest["valide"] = True
        dest["raison"] = None
    elif "valide" not in dest and src.get("valide") is not None:
        dest["valide"] = src.get("valide")
        dest["raison"] = src.get("raison")

    # List fields: stable union. Set union used to scramble requirement
    # order and crash if a model returned an unexpected unhashable value.
    for field in ("systemes_concernes", "perimetres_concernes", "solutions_cibles", "prestations_demandees",
                  "references_anterieures"):
        merged = list(dest.get(field) or [])
        for item in src.get(field) or []:
            if item is not None and item not in merged:
                merged.append(item)
        if merged:
            dest[field] = merged

    # Lignes (list of dicts): union by equality
    dest_lignes = dest.get("lignes") or []
    src_lignes = src.get("lignes") or []
    existing_json = {json.dumps(row, sort_keys=True) for row in dest_lignes}
    for row in src_lignes:
        key = json.dumps(row, sort_keys=True)
        if key not in existing_json:
            existing_json.add(key)
            dest_lignes.append(row)
    if dest_lignes:
        dest["lignes"] = dest_lignes

    # Contenu: concatenate
    dest_contenu = dest.get("contenu") or ""
    src_contenu = src.get("contenu") or ""
    if src_contenu:
        if dest_contenu:
            dest["contenu"] = dest_contenu + "\n" + src_contenu
        else:
            dest["contenu"] = src_contenu

    # Financial totals: last non-null wins
    for field in ("montant_ht", "montant_ttc", "jours_homme"):
        if src.get(field) is not None:
            dest[field] = src[field]


def appliquer_audit(raw_output: dict, audit: dict, source_text: str = "") -> None:
    """Merge only omissions reported by the source-comparison audit."""
    for field in ("client", "date", "reference", "objet"):
        if not raw_output.get(field) and audit.get(field):
            raw_output[field] = audit[field]

    for field, audit_field in (
        ("systemes_concernes", "systemes_manquants"),
        ("prestations_demandees", "exigences_manquantes"),
    ):
        values = list(raw_output.get(field) or [])
        for value in audit.get(audit_field) or []:
            if value and value not in values:
                values.append(value)
        raw_output[field] = values

    addition = audit.get("contenu_manquant")
    if addition and addition not in (raw_output.get("contenu") or ""):
        raw_output["contenu"] = " ".join(
            part for part in (raw_output.get("contenu"), addition) if part
        )

    # Recover named applications embedded in action phrases, e.g.
    # "integrer des services a l'application Mobile Payment". This is a
    # deterministic promotion only; generic lowercase nouns are ignored.
    systems = list(raw_output.get("systemes_concernes") or [])
    searchable = "\n".join([
        source_text,
        raw_output.get("contenu") or "",
        "\n".join(str(value) for value in raw_output.get("prestations_demandees") or []),
    ])
    candidates = re.findall(
        r"(?i:application|systeme|système|module|plateforme|interfaçage avec|interfacage avec)\s+"
        r"((?:[A-Z][\w@&.-]*)(?:[ \t]+[A-Z][\w@&.-]*){0,3})",
        searchable,
    )
    candidates.extend(
        value for value in raw_output.get("prestations_demandees") or []
        if isinstance(value, str) and value.startswith("Solution ")
    )
    for candidate in candidates:
        candidate = candidate.strip(" .,;:")
        if candidate and not any(
            candidate.casefold() in existing.casefold()
            or existing.casefold() in candidate.casefold()
            for existing in systems if isinstance(existing, str)
        ):
            systems.append(candidate)
    raw_output["systemes_concernes"] = systems

    # Generic populations and channels describe scope, not named applications.
    generic_scopes = {
        "applications internes",
        "plateformes digitales",
        "applications digitales",
        "systeme d information",
        "systemes d information",
        "ensemble des utilisateurs",
    }
    named_systems = []
    scopes = list(raw_output.get("perimetres_concernes") or [])
    target_solutions = list(raw_output.get("solutions_cibles") or [])
    for system in raw_output["systemes_concernes"]:
        normalized = " ".join(
            re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(system).casefold()))
            .encode("ascii", "ignore").decode("ascii").split()
        )
        if normalized.startswith(("solution de ", "portail de ")):
            if system not in target_solutions:
                target_solutions.append(system)
        elif normalized in generic_scopes:
            if system not in scopes:
                scopes.append(system)
        else:
            named_systems.append(system)
    raw_output["systemes_concernes"] = named_systems
    raw_output["perimetres_concernes"] = scopes
    raw_output["solutions_cibles"] = target_solutions

    # Numbered annex headings and commercially important requests are
    # cheap to preserve deterministically. The model still explains them;
    # these rules only ensure explicit source lines are not dropped.
    requirements = list(raw_output.get("prestations_demandees") or [])
    source_candidates = re.findall(
        r"(?m)^\s*\d+\s*[-.)]\s*([^\n]{3,140})",
        source_text,
    )
    for pattern in (
        r"[^\n.]*offre\s+financi[eè]re[^\n.]*",
        r"[^\n.]*offre\s+technique[^\n.]*",
        r"[^\n.]*d[eé]lais?\s+de\s+r[eé]alisation[^\n.]*",
    ):
        source_candidates.extend(re.findall(pattern, source_text, flags=re.IGNORECASE))
    for candidate in source_candidates:
        candidate = " ".join(candidate.split()).strip(" -.,;:")
        if candidate and not any(
            candidate.casefold() in str(existing).casefold()
            or str(existing).casefold() in candidate.casefold()
            for existing in requirements
        ):
            requirements.append(candidate)
    raw_output["prestations_demandees"] = requirements


def extraire_document(
    chemin: Path, type_document: str, categories_connues: list[str],
    document_id: str | None = None
) -> Document:
    text = extraire_texte(chemin)
    if type_document == "demande":
        raw_output = extraire_demande_structuree(text, categories_connues)
    else:
        schema = Document.model_json_schema()
        chunks = _chunk_text(text)
        if len(chunks) == 1:
            raw_output = extraire_json(text, schema, type_document, categories_connues)
        else:
            merged: dict = {}
            for chunk in chunks:
                raw_output = extraire_json(chunk, schema, type_document, categories_connues)
                _merge_raw(merged, raw_output)
            raw_output = merged

        audit = auditer_extraction(text, raw_output, type_document)
        appliquer_audit(raw_output, audit, text)
        raw_output["format_offre"], raw_output["format_offre_signals"] = (
            classify_offer_format(text, raw_output)
        )

    raw_output["document_id"] = document_id or str(uuid.uuid4())
    raw_output["fichier_source"] = chemin.name
    raw_output["type"] = type_document
    raw_output["origine"] = "extraite"
    # Pairing is confirmed by the application/user, never guessed during
    # document extraction even though these fields exist in the schema.
    raw_output["paired_document_id"] = None
    raw_output["pairing_method"] = None

    try:
        return Document.model_validate(raw_output)
    except Exception as e:
        raise ValueError(
            f"Validation failed for {chemin.name}: {e}\n"
            f"Model output excerpt: {json.dumps(raw_output, ensure_ascii=False)[:600]}"
        ) from e
