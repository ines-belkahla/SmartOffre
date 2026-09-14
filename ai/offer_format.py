"""Explainable AI classification of the requested/generated offer format."""
from __future__ import annotations

import re
import unicodedata

OfferFormat = str


def _normalize(text: object) -> str:
    value = unicodedata.normalize("NFKD", str(text or "").lower())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value).split())


def classify_offer_format(text: str, extracted: dict | None = None) -> tuple[OfferFormat, list[str]]:
    """Return `simple` or `cahier_des_charges` with matched signals.

    Length is deliberately not a deciding signal: detailed structure and
    explicit wording distinguish the formats more reliably.
    """
    normalized = _normalize(text)
    extracted = extracted or {}
    signals: list[str] = []

    if "cahier des charges" in normalized:
        return "cahier_des_charges", ["mention explicite: cahier des charges"]
    if any(
        phrase in normalized
        for phrase in (
            "offre technique detaillee",
            "offre technique tres detaillee",
            "offre technique developpee et detaillee",
            "offre technique tres developpee et detaillee",
        )
    ):
        return (
            "cahier_des_charges",
            ["demande explicite: offre technique detaillee"],
        )

    patterns = {
        "specifications detaillees": (
            "specifications fonctionnelles",
            "specifications techniques",
            "exigences fonctionnelles",
            "exigences techniques",
        ),
        "architecture technique": ("architecture technique", "architecture cible"),
        "acceptation ou recette": (
            "criteres d acceptation",
            "criteres de recette",
            "plan de recette",
        ),
        "responsabilites": ("responsabilites", "repartition des roles"),
        "prerequis et dependances": ("prerequis", "dependances"),
        "livrables detailles": ("liste des livrables", "livrables attendus"),
        "annexes": ("annexe", "annexes"),
        "perimetre detaille": ("perimetre fonctionnel", "perimetre technique"),
    }
    for label, phrases in patterns.items():
        if any(phrase in normalized for phrase in phrases):
            signals.append(label)

    evidence = extracted.get("extraction_evidence") or {}
    if len(evidence.get("architecture_technique") or []) >= 2:
        signals.append("plusieurs exigences d architecture")
    if len(evidence.get("contraintes") or []) >= 3:
        signals.append("plusieurs contraintes detaillees")
    if len(evidence.get("livrables") or []) >= 3:
        signals.append("plusieurs livrables detailles")
    if len(extracted.get("prestations_demandees") or []) >= 8:
        signals.append("nombreuses exigences distinctes")

    signals = list(dict.fromkeys(signals))
    return ("cahier_des_charges" if len(signals) >= 3 else "simple"), signals


def validate_offer_format_structure(offer: dict, expected_format: str) -> dict:
    """Validate format limits from structured content, not rendered headings."""
    sections = offer.get("sections") or []
    paragraph_counts = [len(section.get("paragraphs") or []) for section in sections]
    titles = {
        _normalize(section.get("title") or section.get("type"))
        for section in sections
        if section.get("title") or section.get("type")
    }
    warnings: list[str] = []

    if expected_format == "simple":
        if len(sections) != 1:
            warnings.append("Une offre simple doit contenir une seule section concise.")
        if any(count > 2 for count in paragraph_counts):
            warnings.append("Une offre simple doit rester concise: 2 paragraphes maximum par section.")
    elif expected_format == "cahier_des_charges":
        if not 2 <= len(sections) <= 25:
            warnings.append("Une offre cahier des charges doit contenir entre 2 et 25 sections.")
        if len(titles) < 2:
            warnings.append("Une offre cahier des charges doit couvrir au moins 2 sections distinctes.")
        if any(count > 4 for count in paragraph_counts):
            warnings.append("Une section detaillee ne doit pas depasser 4 paragraphes.")

    return {
        "passed": not warnings,
        "section_count": len(sections),
        "distinct_section_count": len(titles),
        "warnings": warnings,
    }
