"""Strict AI offer content schema and deterministic Markdown rendering."""
from __future__ import annotations

import re
import unicodedata
from typing import Literal

from langdetect import DetectorFactory, LangDetectException, detect
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .scheduling import delivery_delay_label
from .offer_type import OfferType, RequestedOfferType

FLAT_DAILY_RATE = 340.0
FLAT_RATE_CURRENCY = "DT"

_FORBIDDEN_CONTENT = re.compile(
    r"(?i)(?:taux\s+journalier|(?:dt|tnd)\s*/\s*(?:jour|j\s*/?\s*h)|"
    r"€|\$|\b(?:eur|euros?|usd|dollars?|dt|tnd|dinars?)\b|^\s*#{1,6}\s|\|)"
)
_LANGUAGE_DETECTION_MIN_WORDS = 8
_FRENCH_FUNCTION_WORDS = {
    "au", "aux", "avec", "dans", "de", "des", "du", "et", "la", "le",
    "les", "ou", "pour", "sur", "un", "une",
}
DetectorFactory.seed = 0


def _validate_french_model_text(value: str) -> None:
    for character in value:
        if unicodedata.category(character).startswith("L"):
            character_name = unicodedata.name(character, "")
            if "LATIN" not in character_name:
                raise ValueError("model content must be written only in French")

    words = re.findall(r"[^\W\d_]+", value, flags=re.UNICODE)
    if len(words) < _LANGUAGE_DETECTION_MIN_WORDS:
        return
    try:
        language = detect(value)
    except LangDetectException as error:
        raise ValueError("model content language could not be identified as French") from error
    if language != "fr":
        normalized_words = {word.casefold() for word in words}
        # Short technical labels are frequently misclassified because product
        # names such as Gateway, API and web-service dominate the sentence.
        if len(normalized_words & _FRENCH_FUNCTION_WORDS) >= 2:
            return
        raise ValueError(
            f"model content must be written only in French; detected language: {language}"
        )


def _clean_model_text(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("text must not be empty")
    if _FORBIDDEN_CONTENT.search(value):
        raise ValueError(
            "model content contains presentation syntax, currency, or an internal rate"
        )
    _validate_french_model_text(value)
    return value


class OfferEffortRow(BaseModel):
    nature: str
    designation: str
    task_ids: list[str] = Field(default_factory=list)
    estimation_basis: Literal["catalogue", "precedent", "general_knowledge"] = "general_knowledge"
    profile_code: str = "DEV"
    profile_explanation: str = "Profil interne affecte selon la nature de la tache"
    estimation_explanation: str = "Estimation interne fondee sur la tache a realiser"
    reference_designation: str | None = None
    jours_homme: float = Field(gt=0, le=1000)
    delai: str

    model_config = ConfigDict(extra="forbid")

    @field_validator("profile_code", mode="before")
    @classmethod
    def _validate_profile_code(cls, value):
        from .effort_reference import load_profiles

        code = str(value or "").strip().upper()
        active_codes = {profile.code for profile in load_profiles() if profile.active}
        if code not in active_codes:
            raise ValueError("profile_code must reference an active controlled profile")
        return code

    @model_validator(mode="before")
    @classmethod
    def _ensure_coherent_delay(cls, values):
        """Always derive a safe default; generation reapplies the selected staffing."""
        if not isinstance(values, dict):
            return values
        try:
            delay = delivery_delay_label(
                float(values.get("jours_homme")),
            )
        except (TypeError, ValueError):
            return {**values, "delai": "A confirmer lors du cadrage"}
        return {**values, "delai": delay}

    @field_validator(
        "nature", "designation", "delai", "profile_explanation",
        "estimation_explanation", mode="before",
    )
    @classmethod
    def _validate_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator("delai")
    @classmethod
    def _normalize_delay(cls, value):
        """Convert ISO-style model output into readable French durations."""
        match = re.fullmatch(r"P(\d+)([DW])", value, flags=re.IGNORECASE)
        if not match:
            return value
        amount = int(match.group(1))
        unit = "jour" if match.group(2).upper() == "D" else "semaine"
        return f"{amount} {unit}{'' if amount == 1 else 's'}"


class PlannedSection(BaseModel):
    section_id: str
    title: str
    requirement_ids: list[str] = Field(min_length=1)
    task_ids: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @field_validator("section_id", "title", mode="before")
    @classmethod
    def _validate_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)


class OfferPlan(BaseModel):
    objet: str
    salutation: str = "Monsieur le Directeur General,"
    introduction: list[str] = Field(min_length=1, max_length=2)
    sections: list[PlannedSection] = Field(min_length=1, max_length=25)
    include_financial_section: bool
    payment_conditions: list[str] = Field(default_factory=list, max_length=4)

    model_config = ConfigDict(extra="forbid")

    @field_validator("objet", mode="before")
    @classmethod
    def _validate_object(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator("salutation", mode="before")
    @classmethod
    def _default_salutation(cls, value):
        if not isinstance(value, str) or not value.strip():
            return "Monsieur le Directeur General,"
        return _clean_model_text(value)

    @field_validator("introduction", "payment_conditions", mode="before")
    @classmethod
    def _validate_lists(cls, values):
        if not isinstance(values, list):
            raise ValueError("must be a list")
        return [_clean_model_text(value) for value in values]


class SimpleOfferPlan(OfferPlan):
    """A concise plan for a standard commercial offer."""

    # Accept two model-proposed groups; _normalize_plan consolidates them into
    # the single concise section used by a simple offer.
    sections: list[PlannedSection] = Field(min_length=1, max_length=2)


class DetailedPlannedSection(PlannedSection):
    level: int = Field(default=1, ge=1, le=3)


class DetailedOfferPlan(OfferPlan):
    """A broader plan when the demande requires detailed specifications."""

    sections: list[DetailedPlannedSection] = Field(min_length=2, max_length=25)


class GeneratedSection(BaseModel):
    section_id: str
    paragraphs: list[str] = Field(min_length=1, max_length=8)
    covered_requirement_ids: list[str] = Field(min_length=1)

    model_config = ConfigDict(extra="forbid")

    @field_validator("section_id", mode="before")
    @classmethod
    def _validate_id(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator("paragraphs", mode="before")
    @classmethod
    def _validate_paragraphs(cls, values):
        if not isinstance(values, list):
            raise ValueError("paragraphs must be a list")
        return [_clean_model_text(value) for value in values]


class SimpleGeneratedSection(GeneratedSection):
    paragraphs: list[str] = Field(min_length=1, max_length=2)


class DetailedGeneratedSection(GeneratedSection):
    paragraphs: list[str] = Field(min_length=1, max_length=4)
    bullet_points: list[str] = Field(default_factory=list, max_length=15)

    @field_validator("bullet_points", mode="before")
    @classmethod
    def _validate_bullet_points(cls, values):
        if not isinstance(values, list):
            raise ValueError("bullet_points must be a list")
        return [_clean_model_text(value) for value in values]


class SectionCoverageAudit(BaseModel):
    """Independent assessment of one generated section."""

    covered_requirement_ids: list[str] = Field(
        default_factory=list,
        description="Assigned IDs addressed by the section; a concise commitment counts.",
    )
    missing_requirement_ids: list[str] = Field(
        default_factory=list,
        description="Assigned IDs not addressed at all by the section.",
    )
    unsupported_claims: list[str] = Field(
        default_factory=list,
        description="Client-facing claims not supported by an assigned requirement.",
    )

    model_config = ConfigDict(extra="forbid")


class DecomposedTask(BaseModel):
    """One executable activity inferred from one or more source requirements."""

    task_id: str
    designation: str
    nature: str
    requirement_ids: list[str] = Field(min_length=1)
    resultat_attendu: str

    model_config = ConfigDict(extra="forbid")

    @field_validator("task_id", "designation", "nature", "resultat_attendu", mode="before")
    @classmethod
    def _validate_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)


class TaskDecomposition(BaseModel):
    tasks: list[DecomposedTask] = Field(min_length=1, max_length=30)
    excluded_requirement_ids: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


class TaskEffortEstimate(BaseModel):
    task_id: str
    jours_homme: float = Field(gt=0, le=1000)
    estimation_basis: Literal["catalogue", "precedent", "general_knowledge"]
    reference_designation: str | None = None
    precedent_document_id: str | None = None
    estimation_explanation: str | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("task_id", mode="before")
    @classmethod
    def _validate_id(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)


class TaskEffortEstimation(BaseModel):
    estimates: list[TaskEffortEstimate] = Field(min_length=1, max_length=30)

    model_config = ConfigDict(extra="forbid")


class EffortTable(BaseModel):
    rows: list[OfferEffortRow] = Field(min_length=1, max_length=30)

    model_config = ConfigDict(extra="forbid")


class SimpleEffortTable(EffortTable):
    """Simple offers limit prose, not the implementation work breakdown."""


class AssembledSection(BaseModel):
    section_id: str
    title: str
    paragraphs: list[str] = Field(min_length=1, max_length=8)
    bullet_points: list[str] = Field(default_factory=list, max_length=15)
    level: int = Field(default=1, ge=1, le=3)
    covered_requirement_ids: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @field_validator("section_id", "title", mode="before")
    @classmethod
    def _validate_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator("paragraphs", mode="before")
    @classmethod
    def _validate_paragraphs(cls, values):
        if not isinstance(values, list):
            raise ValueError("paragraphs must be a list")
        return [_clean_model_text(value) for value in values]

    @field_validator("bullet_points", mode="before")
    @classmethod
    def _validate_bullet_points(cls, values):
        if not isinstance(values, list):
            raise ValueError("bullet_points must be a list")
        return [_clean_model_text(value) for value in values]


class HierarchicalOffer(BaseModel):
    objet: str
    salutation: str
    introduction: list[str] = Field(min_length=1, max_length=2)
    systemes_concernes: list[str] = Field(default_factory=list)
    sections: list[AssembledSection] = Field(min_length=1, max_length=25)
    effort_rows: list[OfferEffortRow] = Field(min_length=1, max_length=30)
    requested_offer_type: RequestedOfferType = "auto"
    resolved_offer_type: OfferType = "commercial"
    offer_type_rationale: list[str] = Field(default_factory=list)
    task_decomposition: TaskDecomposition | None = None
    include_financial_section: bool
    financial_table: bool = False
    financial_row_price: float | None = Field(default=None, gt=0)
    payment_conditions: list[str] = Field(default_factory=list, max_length=4)
    closing_text: str = (
        "Veuillez agreer, Monsieur le Directeur General, l'expression de nos "
        "salutations les plus respectueuses."
    )
    signatory_name: str = "[Nom]"
    signatory_title: str = "[Poste]"

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _infer_legacy_offer_type(cls, values):
        if isinstance(values, dict) and "resolved_offer_type" not in values:
            values = {
                **values,
                # Legacy structures receive the safer no-finance policy.
                "resolved_offer_type": "commercial",
            }
        return values

    @model_validator(mode="after")
    def _enforce_offer_type_policy(self):
        if self.resolved_offer_type == "commercial":
            self.include_financial_section = False
            self.financial_table = False
            self.financial_row_price = None
            self.payment_conditions = []
        return self

    @field_validator(
        "objet", "salutation", "closing_text", "signatory_name", "signatory_title",
        mode="before",
    )
    @classmethod
    def _validate_scalars(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator(
        "introduction", "systemes_concernes", "payment_conditions",
        "offer_type_rationale", mode="before"
    )
    @classmethod
    def _validate_lists(cls, values):
        if not isinstance(values, list):
            raise ValueError("must be a list")
        return [_clean_model_text(value) for value in values]


class SectionRevisionFields(BaseModel):
    """Fields that may be changed without replacing a complete section."""

    title: str | None = None
    paragraphs: list[str] | None = Field(default=None, min_length=1, max_length=8)
    bullet_points: list[str] | None = Field(default=None, max_length=15)
    level: int | None = Field(default=None, ge=1, le=3)
    covered_requirement_ids: list[str] | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _require_change(self):
        if not self.model_fields_set:
            raise ValueError("section update must contain at least one changed field")
        return self

    @field_validator("title", mode="before")
    @classmethod
    def _validate_title(cls, value):
        if value is None:
            return value
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator("paragraphs", "bullet_points", mode="before")
    @classmethod
    def _validate_text_lists(cls, values):
        if values is None:
            return values
        if not isinstance(values, list):
            raise ValueError("must be a list")
        return [_clean_model_text(value) for value in values]


class SectionRevisionOperation(BaseModel):
    """Add, partially update, or remove one identified offer section."""

    operation: Literal["add", "update", "remove"]
    section_id: str | None = Field(
        default=None,
        description="Existing section ID targeted by update/remove.",
    )
    section: AssembledSection | None = Field(
        default=None,
        description="Complete new section, used only for add.",
    )
    changes: SectionRevisionFields | None = Field(
        default=None,
        description="Only fields to change on an existing section.",
    )
    after_section_id: str | None = Field(
        default=None,
        description="For add, insert after this existing ID; omit to append.",
    )

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _validate_operation(self):
        if self.operation == "add":
            if self.section is None or self.changes is not None:
                raise ValueError("add requires section and forbids changes")
            if self.section_id is not None and self.section_id != self.section.section_id:
                raise ValueError("add section_id must match the new section")
        elif self.operation == "update":
            if self.section_id is None or self.changes is None or self.section is not None:
                raise ValueError("update requires section_id and changes")
            if self.after_section_id is not None:
                raise ValueError("after_section_id is only valid for add")
        else:
            if self.section_id is None or self.section is not None or self.changes is not None:
                raise ValueError("remove requires only section_id")
            if self.after_section_id is not None:
                raise ValueError("after_section_id is only valid for add")
        return self


class RevisionEffortRow(BaseModel):
    """Model-proposed effort; delivery delay is calculated by application code."""

    nature: str
    designation: str
    task_ids: list[str] = Field(default_factory=list)
    estimation_basis: Literal["catalogue", "precedent", "general_knowledge"] = "general_knowledge"
    jours_homme: float = Field(gt=0, le=1000)

    model_config = ConfigDict(extra="forbid")

    @field_validator("nature", "designation", mode="before")
    @classmethod
    def _validate_text(cls, value):
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)


class EffortRowRevisionFields(BaseModel):
    nature: str | None = None
    designation: str | None = None
    task_ids: list[str] | None = None
    estimation_basis: Literal["catalogue", "precedent", "general_knowledge"] | None = None
    jours_homme: float | None = Field(default=None, gt=0, le=1000)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _require_change(self):
        if not self.model_fields_set:
            raise ValueError("effort-row update must contain at least one changed field")
        return self

    @field_validator("nature", "designation", mode="before")
    @classmethod
    def _validate_text(cls, value):
        if value is None:
            return value
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)


class EffortRowRevisionOperation(BaseModel):
    """Add, partially update, or remove one effort row by designation."""

    operation: Literal["add", "update", "remove"]
    target_designation: str | None = Field(
        default=None,
        description="Current exact designation targeted by update/remove.",
    )
    row: RevisionEffortRow | None = Field(
        default=None,
        description="Complete new effort row, used only for add.",
    )
    changes: EffortRowRevisionFields | None = Field(
        default=None,
        description="Only fields to change on an existing effort row.",
    )
    after_designation: str | None = Field(
        default=None,
        description="For add, insert after this existing row; omit to append.",
    )

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _validate_operation(self):
        if self.operation == "add":
            if self.row is None or self.changes is not None:
                raise ValueError("add requires row and forbids changes")
            if (
                self.target_designation is not None
                and self.target_designation != self.row.designation
            ):
                raise ValueError("add target_designation must match the new row")
        elif self.operation == "update":
            if self.target_designation is None or self.changes is None or self.row is not None:
                raise ValueError("update requires target_designation and changes")
            if self.after_designation is not None:
                raise ValueError("after_designation is only valid for add")
        else:
            if self.target_designation is None or self.row is not None or self.changes is not None:
                raise ValueError("remove requires only target_designation")
            if self.after_designation is not None:
                raise ValueError("after_designation is only valid for add")
        return self


class OfferRevisionPatch(BaseModel):
    """Targeted operations and scalar fields for one engineer instruction."""

    objet: str | None = None
    salutation: str | None = Field(
        default=None,
        description="Recipient greeting near the top of the offer, not the sender signature.",
    )
    introduction: list[str] | None = Field(default=None, min_length=1, max_length=2)
    systemes_concernes: list[str] | None = None
    section_operations: list[SectionRevisionOperation] = Field(default_factory=list, max_length=25)
    effort_row_operations: list[EffortRowRevisionOperation] = Field(default_factory=list, max_length=30)
    include_financial_section: bool | None = None
    financial_table: bool | None = None
    payment_conditions: list[str] | None = Field(default=None, max_length=4)
    closing_text: str | None = Field(
        default=None,
        description="Polite closing sentence at the bottom of the offer.",
    )
    signatory_name: str | None = Field(
        default=None,
        description="Sender name replacing the [Nom] placeholder at the bottom.",
    )
    signatory_title: str | None = Field(
        default=None,
        description="Sender role replacing the [Poste] placeholder at the bottom.",
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator(
        "objet", "salutation", "closing_text", "signatory_name", "signatory_title",
        mode="before",
    )
    @classmethod
    def _validate_optional_scalars(cls, value):
        if value is None:
            return value
        if not isinstance(value, str):
            raise ValueError("must be text")
        return _clean_model_text(value)

    @field_validator(
        "introduction", "systemes_concernes", "payment_conditions", mode="before"
    )
    @classmethod
    def _validate_optional_lists(cls, values):
        if values is None:
            return values
        if not isinstance(values, list):
            raise ValueError("must be a list")
        return [_clean_model_text(value) for value in values]


_INTERNAL_NOTICE_PATTERNS = (
    re.compile(
        r"brouillon\s+g[eé]n[eé]r[eé]\s+automatiquement\s*[-–—:]?\s*"
        r"[aà]\s+v[eé]rifier\s+avant\s+envoi",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:warning|avertissement|commentaires? internes?|"
        r"v[eé]rifications? automatiques?)\s*[:：].*$",
        re.IGNORECASE,
    ),
)
_GENERIC_SERVICE_TITLE = re.compile(r"\boffre de services?\b", re.IGNORECASE)


def sanitize_offer_content(content: str) -> str:
    """Remove internal generation notices from client-facing offer content."""
    clean_lines = []
    for line in content.splitlines():
        cleaned = _GENERIC_SERVICE_TITLE.sub("Proposition commerciale", line)
        for pattern in _INTERNAL_NOTICE_PATTERNS:
            cleaned = pattern.sub("", cleaned)
        if cleaned.strip():
            clean_lines.append(cleaned.rstrip())
        elif clean_lines and clean_lines[-1] != "":
            clean_lines.append("")
    return "\n".join(clean_lines).strip()


def sanitize_offer_title(title: str) -> str:
    """Replace the generic generated title with a client-facing title."""
    return _GENERIC_SERVICE_TITLE.sub("Proposition commerciale", title).strip()


def _format_number(value: float) -> str:
    if value.is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _format_money(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")


def render_offer(
    offer: HierarchicalOffer,
    daily_rate: float | None = None,
    currency: str = "DT",
    detailed: bool = False,
) -> str:
    """Render model-selected content with code-controlled presentation."""
    lines = [f"Objet : {offer.objet}", "", offer.salutation, ""]
    for paragraph in offer.introduction:
        lines.extend((paragraph, ""))

    if offer.systemes_concernes:
        lines.extend((
            "**Systemes concernes :** " + ", ".join(offer.systemes_concernes) + ".",
            "",
        ))

    counters = [0, 0, 0]
    previous_level = 1
    for index, section in enumerate(offer.sections, start=1):
        title = section.title
        if detailed:
            level = min(section.level, previous_level + 1)
            if index == 1:
                level = 1
            counters[level - 1] += 1
            for counter_index in range(level, len(counters)):
                counters[counter_index] = 0
            number = ".".join(str(value) for value in counters[:level])
            title = f"{number} {title}"
            previous_level = level
            heading = "#" * (level + 2)
        else:
            heading = "###"
        lines.extend((f"{heading} {title}", ""))
        for paragraph in section.paragraphs:
            lines.extend((paragraph, ""))
        for bullet_point in section.bullet_points:
            lines.append(f"- {bullet_point}")
        if section.bullet_points:
            lines.append("")

    lines.extend((
        "### Estimation des charges et delais",
        "",
        "| Designation | Nombre de jours/Homme | Delais de realisation |",
        "|---|---|---|",
    ))
    total_days = sum(row.jours_homme for row in offer.effort_rows)
    public_delay = delivery_delay_label(total_days)
    for row in offer.effort_rows:
        lines.append(
            f"| {row.designation} | {_format_number(row.jours_homme)} J/H | "
            f"{row.delai} |"
        )
    lines.append(
        f"| Charge globale de realisation | {_format_number(total_days)} J/H | "
        f"{public_delay} |"
    )
    lines.append("")

    if offer.resolved_offer_type != "commercial" and offer.include_financial_section and (
        daily_rate is not None or offer.financial_row_price is not None
    ):
        total_price = (
            offer.financial_row_price * len(offer.effort_rows)
            if offer.financial_row_price is not None
            else total_days * daily_rate
        )
        lines.extend(("### Offre financiere", ""))
        if offer.financial_table:
            lines.extend((
                "| Tache | Charge | Prix HT |",
                "|---|---|---|",
            ))
            lines.append(
                f"| Charge globale de realisation | {_format_number(total_days)} J/H | "
                f"{_format_money(total_price)} {currency} |"
            )
            lines.append("")
        lines.extend((
            f"Montant total HT : {_format_money(total_price)} {currency}.",
            "",
        ))

    if offer.payment_conditions:
        lines.extend(("### Conditions de paiement", ""))
        for condition in offer.payment_conditions:
            lines.append(f"- {condition}")
        lines.append("")

    lines.extend((
        offer.closing_text,
        offer.signatory_name,
        offer.signatory_title,
    ))
    return "\n".join(lines)
