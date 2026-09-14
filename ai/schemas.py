"""
AI data schema for both demande and offre documents.

- Anchor fields (systemes_concernes, prestations_demandees) give
  retrieval something precise to match on, instead of relying only on
  free-text comparison.
- `extra="allow"` lets the model attach category-specific fields
  without needing a new pydantic class per category.
- Field declaration order = JSON key order in the saved files (pydantic
  serializes in declaration order) -- reorder the fields below to
  reorder the output, nothing else needs to change.
"""
from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


def _ensure_list(v):
    """
    Ollama's `format="json"` guarantees valid JSON, not that it matches
    our exact field types. The model sometimes writes `null` for an
    absent list field instead of `[]` -- a pydantic `default_factory`
    only applies when the key is MISSING, not when it's present but
    `null`, so without this an explicit null crashes validation. Also
    wraps a bare single value in a list, in case the model returns one
    item directly instead of a one-item list.
    """
    if v is None:
        return []
    if isinstance(v, list):
        return [item for item in v if item is not None]
    return [v]


def _ensure_str_or_none(v):
    """The model sometimes returns a bare number for a field typed as an
    optional string (e.g. a table quantity as 5000.0 instead of "5000").
    Coerce it to a clean string instead of rejecting the document."""
    if v is None:
        return v
    if isinstance(v, str):
        stripped = v.strip()
        if stripped.lower() in {"null", "none", "n/a", "-"}:
            return None
        return stripped
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _ensure_float_or_none(v):
    """Coerces common French number formatting (space as thousands
    separator, comma as decimal separator -- e.g. "150 000,500") into a
    float. Returns None if unparseable rather than raising -- a missing
    amount is far less harmful than losing the whole record over it."""
    if v is None or isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        cleaned = v.replace(" ", "").replace("\u00a0", "").replace(",", ".")
        try:
            return float(cleaned)
        except ValueError:
            return None
    return v


class LigneFinanciere(BaseModel):
    """One row of a pricing table. `prix_unitaire_ht` and `montant_ht`
    are nullable because some offers price each line individually, while
    others give a single lump sum covering several lines -- both are
    valid, real-world patterns seen in the actual documents."""

    designation: str
    quantite: Optional[str] = None
    prix_unitaire_ht: Optional[float] = None
    remise_pct: Optional[float] = None
    montant_ht: Optional[float] = None

    @field_validator("quantite", mode="before")
    @classmethod
    def _coerce_quantite(cls, v):
        return _ensure_str_or_none(v)

    @field_validator("prix_unitaire_ht", "remise_pct", "montant_ht", mode="before")
    @classmethod
    def _coerce_amounts(cls, v):
        return _ensure_float_or_none(v)


class Document(BaseModel):
    document_id: str
    fichier_source: str
    type: Literal["demande", "offre"]
    categorie: str  # e.g. demande_service, demande_financiere, offre_service, offre_financiere...
    format_offre: Literal["simple", "cahier_des_charges", "indetermine"] = "indetermine"
    format_offre_signals: list[str] = Field(default_factory=list)
    origine: str = "extraite"  # "extraite" (real document) or "generee_acceptee" (accepted AI draft)

    valide: Optional[bool] = None
    raison: Optional[str] = None

    client: Optional[str] = None
    date: Optional[str] = None
    reference: Optional[str] = None  # this document's OWN reference -- always one value, never a list
    objet: Optional[str] = None

    # Confirmed one-to-one relationship to the corresponding demande or
    # offer. This is application metadata, never extracted by the model.
    paired_document_id: Optional[str] = None
    pairing_method: Optional[str] = None  # "manual" or "generated_together"

    # Named systems are distinct from generic application populations/scopes.
    systemes_concernes: list[str] = Field(default_factory=list)
    perimetres_concernes: list[str] = Field(default_factory=list)
    solutions_cibles: list[str] = Field(default_factory=list)
    prestations_demandees: list[str] = Field(default_factory=list)
    references_anterieures: list[str] = Field(default_factory=list)  # OTHER documents cited here -- never this one's own reference
    contenu: Optional[str] = None

    lignes: list[LigneFinanciere] = Field(default_factory=list)
    montant_ht: Optional[float] = None
    montant_ttc: Optional[float] = None
    jours_homme: Optional[float] = None

    model_config = ConfigDict(extra="allow")

    @field_validator(
        "systemes_concernes", "perimetres_concernes", "solutions_cibles",
        "prestations_demandees", "references_anterieures",
        "format_offre_signals", "lignes",
        mode="before",
    )
    @classmethod
    def _coerce_lists(cls, v):
        return _ensure_list(v)

    @field_validator("montant_ht", "montant_ttc", "jours_homme", mode="before")
    @classmethod
    def _coerce_amounts(cls, v):
        return _ensure_float_or_none(v)

    @field_validator("reference", "client", "paired_document_id", "pairing_method", mode="before")
    @classmethod
    def _coerce_reference_and_client(cls, v):
        return _ensure_str_or_none(v)
    @field_validator("contenu", "objet", mode="before")
    @classmethod
    def _clean_text_fields(cls, v):
        v = _ensure_str_or_none(v)  # coerce first, THEN clean -- .split() on a non-str crashes
        if v is None:
            return v
        return " ".join(v.split())
