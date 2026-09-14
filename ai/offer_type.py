"""Deterministic selection of the client-facing offer type."""
from __future__ import annotations

import unicodedata
from typing import Literal

OfferType = Literal["commercial", "technical"]
RequestedOfferType = Literal["auto", "commercial", "technical"]


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(
        "".join(char for char in value if not unicodedata.combining(char)).split()
    )


def resolve_offer_type(
    source_text: str,
    requested: RequestedOfferType = "auto",
) -> tuple[OfferType, list[str]]:
    """Resolve AUTO from explicit source signals and explain the decision."""
    if requested == "commercial":
        return "commercial", ["Type commercial choisi par l'utilisateur"]
    if requested == "technical":
        return "technical", ["Type technique choisi par l'utilisateur"]

    normalized = _normalize(source_text)
    technical_phrases = (
        "offre technique",
        "cahier des charges",
        "specifications techniques",
        "specifications fonctionnelles",
        "architecture technique",
        "dossier technique",
        "criteres d acceptation",
    )
    commercial_phrases = (
        "offre commerciale",
        "proposition commerciale",
        "estimation en jours homme",
        "estimation en jour homme",
        "charge en jours homme",
        "charge en jour homme",
    )
    technical_matches = [phrase for phrase in technical_phrases if phrase in normalized]
    commercial_matches = [phrase for phrase in commercial_phrases if phrase in normalized]

    if technical_matches:
        return "technical", [
            "La demande exige un document technique detaille",
            *[f"Signal detecte : {phrase}" for phrase in technical_matches],
        ]
    if commercial_matches:
        return "commercial", [
            "La demande exige une proposition commerciale en J/H",
            *[f"Signal detecte : {phrase}" for phrase in commercial_matches],
        ]
    return "commercial", [
        "Aucun signal technique detaille detecte ; type commercial applique par defaut"
    ]
