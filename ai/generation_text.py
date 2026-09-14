"""Text normalization and source-grounding helpers for offer generation."""
import re
import unicodedata


def _normalize_label(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join(
        re.sub(
            r"[^a-z0-9]+",
            " ",
            "".join(char for char in text if not unicodedata.combining(char)),
        ).split()
    )


def _normalized_demande_text(demande: dict) -> str:
    return _normalize_label(" ".join(
        str(demande.get(field) or "")
        for field in (
            "objet", "contenu", "prestations_demandees", "systemes_concernes"
        )
    ))


def _source_excerpt(value: str, source_text: str | None) -> str | None:
    """Return a short exact source excerpt without another model call."""
    if not source_text:
        return None
    pattern = re.escape(value).replace(r"\ ", r"\s+")
    match = re.search(pattern, source_text, flags=re.IGNORECASE)
    if match is None:
        return None
    line_start = source_text.rfind("\n", 0, match.start()) + 1
    line_end = source_text.find("\n", match.end())
    if line_end < 0:
        line_end = len(source_text)
    return " ".join(source_text[line_start:line_end].split())[:300]


def _requirements_with_ids(
    demande: dict,
    source_text: str | None = None,
) -> list[dict]:
    systems = {
        _normalize_label(value)
        for value in demande.get("systemes_concernes") or []
    }
    requirements = []
    seen_requirements = set()
    for raw_value in demande.get("prestations_demandees") or []:
        value = str(raw_value).strip()
        normalized = _normalize_label(value)
        if (
            not value
            or not normalized
            or normalized in seen_requirements
            or normalized in systems
            or _is_offer_instruction(value)
            or _is_bare_context_label(value)
        ):
            continue
        seen_requirements.add(normalized)
        requirements.append(value)
    if not requirements and demande.get("contenu"):
        requirements = [str(demande["contenu"]).strip()]
    evidence_by_value = {}
    extraction_evidence = demande.get("extraction_evidence") or {}
    for facts in extraction_evidence.values():
        if not isinstance(facts, list):
            continue
        for fact in facts:
            if isinstance(fact, dict) and fact.get("value") and fact.get("evidence"):
                evidence_by_value[str(fact["value"]).casefold()] = fact

    result = []
    for index, value in enumerate(requirements, start=1):
        fact = evidence_by_value.get(value.casefold(), {})
        result.append({
            "id": f"R{index}",
            "text": value,
            "evidence": fact.get("evidence") or _source_excerpt(value, source_text),
            "source_ref": fact.get("source_ref"),
        })
    return result


def _internal_ids_in_text(values: list[str], internal_ids: list[str]) -> list[str]:
    """Return only exact traceability IDs exposed in client-facing text."""
    combined = "\n".join(values)
    return [
        internal_id
        for internal_id in internal_ids
        if re.search(
            rf"(?<![A-Za-z0-9]){re.escape(internal_id)}(?![A-Za-z0-9])",
            combined,
            flags=re.IGNORECASE,
        )
    ]


def _remove_internal_ids(value: str, internal_ids: list[str]) -> str:
    """Last-resort cleanup after model feedback, scoped to IDs in this offer."""
    cleaned = value
    for internal_id in sorted(internal_ids, key=len, reverse=True):
        token = re.escape(internal_id)
        cleaned = re.sub(
            rf"(?i)\b(?:la\s+|le\s+|l['’]\s*)?{token}\b",
            "cette exigence",
            cleaned,
        )
    return " ".join(cleaned.split())


_STOCK_SECTION_OPENINGS = (
    "pour repondre a vos besoins",
    "afin de repondre a vos besoins",
    "pour repondre a votre demande",
    "dans le cadre de votre demande",
    "suite a votre demande",
    "conformement a votre demande",
)
_DEMAND_LETTER_MARKERS = (
    "objet demande d offre",
    "nous vous sollicitons",
    "nous restons a votre disposition",
)


def _starts_with_stock_opening(value: str) -> bool:
    normalized = _normalize_label(value)
    return any(normalized.startswith(prefix) for prefix in _STOCK_SECTION_OPENINGS)


def _copies_source_text(value: str, source_text: str | None) -> bool:
    """Detect long verbatim source spans while allowing short technical terms."""
    normalized = _normalize_label(value)
    if any(marker in normalized for marker in _DEMAND_LETTER_MARKERS):
        return True
    if normalized.startswith("monsieur "):
        return True
    value_words = normalized.split()
    source_words = _normalize_label(source_text).split()
    shingle_size = 16
    if len(value_words) < shingle_size or len(source_words) < shingle_size:
        return False
    source_shingles = {
        tuple(source_words[index:index + shingle_size])
        for index in range(len(source_words) - shingle_size + 1)
    }
    return any(
        tuple(value_words[index:index + shingle_size]) in source_shingles
        for index in range(len(value_words) - shingle_size + 1)
    )


def _strip_stock_opening(value: str) -> str:
    cleaned = re.sub(
        r"(?i)^\s*(?:(?:afin\s+de|pour)\s+r[eé]pondre\s+"
        r"(?:[àa]\s+)?(?:vos\s+besoins|votre\s+demande)|"
        r"dans\s+le\s+cadre\s+de\s+votre\s+demande|"
        r"suite\s+[àa]\s+votre\s+demande|"
        r"conform[eé]ment\s+[àa]\s+votre\s+demande)\s*[,;:]?\s*",
        "",
        value,
    ).strip()
    if cleaned:
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def _is_offer_instruction(value: str) -> bool:
    """Keep output-format requests out of technical sections and effort rows."""
    normalized = _normalize_label(value)
    return any(
        phrase in normalized
        for phrase in (
            "offre financiere",
            "offre technique",
            "proposition financiere",
            "proposition technique",
            "meilleure offre",
            "delais estimatifs",
            "delais de realisation",
            "planning de realisation",
            "fournir les delais",
            "proposer les delais",
            "estimation des charges",
            "estimer les charges",
            "fournir estimation",
        )
    )


def _is_bare_context_label(value: str) -> bool:
    """Exclude short context labels that do not request implementation work."""
    words = _normalize_label(value).split()
    return len(words) <= 4 and bool(words) and words[0] == "processus"


def _clean_introduction(
    paragraphs: list[str],
    objet: str,
    source_text: str | None = None,
) -> list[str]:
    cleaned = [
        _strip_stock_opening(paragraph)
        for paragraph in paragraphs
        if not re.match(
            r"(?i)^\s*(?:objet|syst[eè]mes?\s+concern[eé]s?)\s*:",
            paragraph,
        )
        and not re.match(
            r"(?i)^\s*(?:la\s+)?banque\s+(?:souhaite|recherche|demande|"
            r"envisage|veut|se\s+propose\s+de|a\s+besoin\s+de)\b",
            paragraph,
        )
        and not _copies_source_text(paragraph, source_text)
    ]
    cleaned = [paragraph for paragraph in cleaned if paragraph]
    subject = re.sub(r"(?i)^\s*offre\s+(?:de\s+|d['’])?", "", objet).strip()
    return cleaned or [f"Cette offre presente notre proposition pour {subject}."]


def _normalize_offer_object(value: str) -> str:
    """Turn a request object into an offer object regardless of model wording."""
    subject = re.sub(r"(?i)^\s*objet\s*:\s*", "", value).strip(" .:-")
    subject = re.sub(
        r"(?i)^\s*(?:demande\s+d['’]?offre(?:\s+de\s+service)?|demande\s+de|offre(?:\s+de\s+service)?)\s*[:\-]?\s*",
        "",
        subject,
    ).strip(" .:-")
    if not subject:
        return "Proposition commerciale"
    if subject.casefold().startswith(("de ", "d'", "d’")):
        return f"Offre {subject}"
    return f"Offre de {subject}"


def _requirement_context(requirement: dict) -> str:
    evidence = requirement.get("evidence")
    if not evidence:
        return requirement["text"]
    source_ref = requirement.get("source_ref")
    location = f" ({source_ref})" if source_ref else ""
    return f"{requirement['text']}\n  Exact source{location}: {evidence}"
