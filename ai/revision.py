"""Targeted operations for revising an existing structured offer."""
import re
import unicodedata
from collections.abc import Callable

from pydantic import ValidationError

from .composition import _audit_section, _summarize_coverage
from .effort_planning import (
    _apply_delivery_delays,
    _effort_traceability_issues,
    _profile_for_text,
)
from .generation_prompts import REVISION_SYSTEM_PROMPT
from .generation_text import _normalize_label, _requirement_context, _requirements_with_ids
from .llm_client import generer_modele_structure
from .offer_structure import (
    AssembledSection,
    FLAT_DAILY_RATE,
    FLAT_RATE_CURRENCY,
    GeneratedSection,
    HierarchicalOffer,
    OfferEffortRow,
    OfferRevisionPatch,
    SectionCoverageAudit,
    render_offer,
)
from .quality import text_mentions_payment_conditions


class RevisionApplicationError(ValueError):
    """The generated revision plan could not produce a targeted change."""


def _explicit_uniform_task_price(instruction: str) -> float | None:
    """Read a price explicitly assigned to every task; never infer an amount."""
    text = unicodedata.normalize("NFKD", instruction.casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    patterns = (
        r"\b(?:chacun(?:e)?|chaque\s+(?:tache|ligne)|par\s+(?:tache|ligne))\b"
        r".{0,100}?\b(?:prix|montant|cout)\b\s*(?:de|a|:|=)?\s*"
        r"(\d[\d\s\u00a0]*(?:[.,]\d{1,2})?)\s*(?:dt|tnd|dinars?)\b",
        r"\b(?:prix|montant|cout)\b\s*(?:de|a|:|=)?\s*"
        r"(\d[\d\s\u00a0]*(?:[.,]\d{1,2})?)\s*(?:dt|tnd|dinars?)\b"
        r".{0,100}?\b(?:pour|par)\s+(?:chaque|chacun(?:e)?)\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.DOTALL)
        if not match:
            continue
        raw = match.group(1).replace(" ", "").replace("\u00a0", "")
        if "," in raw and "." in raw:
            raw = raw.replace(".", "").replace(",", ".")
        elif "," in raw:
            raw = raw.replace(",", ".")
        amount = float(raw)
        return amount if amount > 0 else None
    return None


def _find_unique_effort_row(rows: list[OfferEffortRow], designation: str) -> int:
    matches = [
        index
        for index, row in enumerate(rows)
        if _normalize_label(row.designation) == _normalize_label(designation)
    ]
    if len(matches) != 1:
        raise RevisionApplicationError(
            f"La ligne d'effort cible '{designation}' est absente ou ambigue."
        )
    return matches[0]


def _apply_section_operations(
    current: HierarchicalOffer,
    patch: OfferRevisionPatch,
) -> set[str]:
    changed_section_ids: set[str] = set()
    for operation in patch.section_operations:
        section_indexes = {
            section.section_id: index for index, section in enumerate(current.sections)
        }
        if len(section_indexes) != len(current.sections):
            raise RevisionApplicationError(
                "Les identifiants de section existants ne sont pas uniques."
            )
        if operation.operation == "add":
            section = operation.section
            if section.section_id in section_indexes:
                suffix = 1
                while f"REV-{suffix}" in section_indexes:
                    suffix += 1
                section = section.model_copy(update={"section_id": f"REV-{suffix}"})
            insert_at = len(current.sections)
            if operation.after_section_id is not None:
                if operation.after_section_id not in section_indexes:
                    raise RevisionApplicationError(
                        f"La section de placement '{operation.after_section_id}' est introuvable."
                    )
                insert_at = section_indexes[operation.after_section_id] + 1
            current.sections.insert(insert_at, section)
            changed_section_ids.add(section.section_id)
        elif operation.operation == "update":
            if operation.section_id not in section_indexes:
                raise RevisionApplicationError(
                    f"La section cible '{operation.section_id}' est introuvable."
                )
            index = section_indexes[operation.section_id]
            existing = current.sections[index]
            updated = AssembledSection.model_validate({
                **existing.model_dump(),
                **operation.changes.model_dump(exclude_none=True),
            })
            if updated != existing:
                current.sections[index] = updated
                changed_section_ids.add(operation.section_id)
        else:
            if operation.section_id not in section_indexes:
                raise RevisionApplicationError(
                    f"La section cible '{operation.section_id}' est introuvable."
                )
            current.sections.pop(section_indexes[operation.section_id])
            changed_section_ids.add(operation.section_id)
    return changed_section_ids


def _apply_effort_operations(current: HierarchicalOffer, patch: OfferRevisionPatch) -> bool:
    changed = False
    for operation in patch.effort_row_operations:
        if operation.operation == "add":
            if any(
                _normalize_label(row.designation) == _normalize_label(operation.row.designation)
                for row in current.effort_rows
            ):
                raise RevisionApplicationError(
                    f"La ligne d'effort '{operation.row.designation}' existe deja."
                )
            row = OfferEffortRow.model_validate(operation.row.model_dump())
            insert_at = len(current.effort_rows)
            if operation.after_designation is not None:
                insert_at = _find_unique_effort_row(
                    current.effort_rows, operation.after_designation
                ) + 1
            current.effort_rows.insert(insert_at, row)
            changed = True
        elif operation.operation == "update":
            index = _find_unique_effort_row(
                current.effort_rows, operation.target_designation
            )
            existing = current.effort_rows[index]
            updated = OfferEffortRow.model_validate({
                **existing.model_dump(),
                **operation.changes.model_dump(exclude_none=True),
            })
            if updated != existing:
                current.effort_rows[index] = updated
                changed = True
        else:
            index = _find_unique_effort_row(
                current.effort_rows, operation.target_designation
            )
            current.effort_rows.pop(index)
            changed = True
    return changed


def revise_offer(
    current_structure: dict,
    instruction: str,
    demande_structuree: dict,
    source_text: str | None = None,
    *,
    generate_model: Callable = generer_modele_structure,
) -> tuple[dict, str, dict]:
    """Apply one targeted instruction to the current structured draft."""
    current = HierarchicalOffer.model_validate(current_structure)
    normalized_instruction = _normalize_label(instruction)
    financial_edit = any(
        phrase in normalized_instruction
        for phrase in (
            "offre financiere", "proposition financiere", "financier", "prix",
            "montant", "tarif", "cout", "budget", "chiffrage",
        )
    )
    payment_edit = text_mentions_payment_conditions(instruction)
    prompt = (
        "Current structured offer:\n"
        + current.model_dump_json(indent=2)
        + "\n\nRequested change:\n"
        + instruction
        + "\n\nReturn only the fields needed for that requested change."
    )
    patch = (
        OfferRevisionPatch()
        if financial_edit and not payment_edit
        else generate_model(prompt, REVISION_SYSTEM_PROMPT, OfferRevisionPatch)
    )
    changes = patch.model_dump(
        exclude_none=True,
        exclude={"section_operations", "effort_row_operations"},
    )
    systems_edit = any(
        phrase in normalized_instruction
        for phrase in ("systeme", "liste des systemes")
    )
    raw_instruction = instruction.casefold()
    signature_edit = "[nom]" in raw_instruction or "[poste]" in raw_instruction or any(
        phrase in normalized_instruction
        for phrase in (
            "signature", "signataire", "nom et poste", "bas de la page", "en bas",
            "bottom of the page", "at the bottom", "closing",
        )
    )
    recipient_edit = any(
        phrase in normalized_instruction
        for phrase in ("salutation", "destinataire", "en tete", "en haut")
    )

    if financial_edit and not payment_edit:
        changes = {
            key: value
            for key, value in changes.items()
            if key in {"include_financial_section", "financial_table"}
        }
        changes["include_financial_section"] = True
        if current.include_financial_section or any(
            word in normalized_instruction for word in ("tableau", "table")
        ):
            changes["financial_table"] = True
        explicit_row_price = _explicit_uniform_task_price(instruction)
        if explicit_row_price is not None:
            changes["financial_row_price"] = explicit_row_price
        elif any(
            phrase in normalized_instruction
            for phrase in ("taux journalier", "prix calcule", "recalcul")
        ):
            changes["financial_row_price"] = None
    if not systems_edit:
        changes.pop("systemes_concernes", None)
    if not payment_edit:
        changes.pop("payment_conditions", None)
    signature_fields = {"closing_text", "signatory_name", "signatory_title"}
    if (signature_edit or signature_fields.intersection(changes)) and not recipient_edit:
        changes.pop("salutation", None)
    if recipient_edit and not signature_edit:
        for field in signature_fields:
            changes.pop(field, None)

    original_efforts = {
        _normalize_label(row.designation): row.model_dump()
        for row in current.effort_rows
    }
    revised = HierarchicalOffer.model_validate({**current.model_dump(), **changes})
    changed_section_ids = _apply_section_operations(revised, patch)
    effort_changed = _apply_effort_operations(revised, patch)
    if financial_edit and not payment_edit:
        revised.sections = current.sections
        changed_section_ids.clear()
    try:
        revised = HierarchicalOffer.model_validate(revised.model_dump())
    except ValidationError as error:
        raise RevisionApplicationError(
            "Le plan de modification produirait une structure d'offre invalide."
        ) from error
    if revised == current:
        raise RevisionApplicationError(
            "La modification demandee n'a produit aucun changement effectif."
        )
    if effort_changed:
        for row in revised.effort_rows:
            previous = original_efforts.get(_normalize_label(row.designation))
            if (
                previous is None
                or previous.get("jours_homme") != row.jours_homme
                or previous.get("nature") != row.nature
            ):
                profile = _profile_for_text(
                    f"{row.nature} {row.designation}", revised.resolved_offer_type
                )
                row.profile_code = profile.code
                row.profile_explanation = f"{profile.name} : {profile.description}"
                row.estimation_basis = "general_knowledge"
                row.reference_designation = None
                row.estimation_explanation = (
                    "Estimation ajustee lors de la revision par l'ingenieur"
                )
    current_ids = {
        section.section_id: section.covered_requirement_ids
        for section in current.sections
    }
    for section in revised.sections:
        if not section.covered_requirement_ids:
            section.covered_requirement_ids = current_ids.get(section.section_id, [])

    requirements = _requirements_with_ids(demande_structuree, source_text)
    requirements_by_id = {
        item["id"]: _requirement_context(item) for item in requirements
    }
    audits = []
    for section in revised.sections:
        assigned = {
            requirement_id: requirements_by_id[requirement_id]
            for requirement_id in section.covered_requirement_ids
            if requirement_id in requirements_by_id
        }
        if assigned and section.section_id in changed_section_ids:
            generated = GeneratedSection(
                section_id=section.section_id,
                paragraphs=section.paragraphs,
                covered_requirement_ids=section.covered_requirement_ids,
            )
            audit = _audit_section(generated, assigned, generate_model)
            section.covered_requirement_ids = audit.covered_requirement_ids
            audits.append(audit)
        elif assigned:
            audits.append(SectionCoverageAudit(
                covered_requirement_ids=list(assigned),
                missing_requirement_ids=[],
            ))

    coverage = _summarize_coverage(requirements, audits, revised.task_decomposition)
    coverage["engineer_authorized_revision"] = True
    changed_fields = set(changes)
    if changed_section_ids:
        changed_fields.add("sections")
    if effort_changed:
        changed_fields.add("effort_rows")
    coverage["revision_changed_fields"] = sorted(changed_fields)
    _apply_delivery_delays(revised.effort_rows)
    if revised.task_decomposition is not None:
        coverage["task_decomposition"] = revised.task_decomposition.model_dump()
        coverage["decomposition_issues"] = _effort_traceability_issues(
            revised.effort_rows,
            revised.task_decomposition,
        )
        coverage["estimation_issues"] = []
    rendered = render_offer(
        revised,
        daily_rate=FLAT_DAILY_RATE,
        currency=FLAT_RATE_CURRENCY,
        detailed=demande_structuree.get("format_offre") == "cahier_des_charges",
    )
    return revised.model_dump(), rendered, coverage
