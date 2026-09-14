"""Generate one offer from one demande and expose compatibility helpers."""
import json
from datetime import datetime, timezone

from . import composition as _composition
from . import effort_planning as _effort_planning
from . import revision as _revision
from .effort_reference import load_effort_reference
from .extract import extraire_demande_structuree
from .generation_prompts import (
    EFFORT_SYSTEM_PROMPT,
    FORMAT_INSTRUCTIONS,
    OFFER_TYPE_INSTRUCTIONS,
    PLAN_SYSTEM_PROMPT,
    REVISION_SYSTEM_PROMPT,
    SECTION_AUDIT_SYSTEM_PROMPT,
    SECTION_SYSTEM_PROMPT,
    TASK_DECOMPOSITION_SYSTEM_PROMPT,
)
from .generation_text import (
    _clean_introduction,
    _copies_source_text,
    _internal_ids_in_text,
    _normalize_label,
    _normalize_offer_object,
    _normalized_demande_text,
    _remove_internal_ids,
    _requirement_context,
    _requirements_with_ids,
    _starts_with_stock_opening,
    _strip_stock_opening,
)
from .llm_client import generer_modele_structure
from .offer_structure import (
    AssembledSection,
    DetailedGeneratedSection,
    DetailedOfferPlan,
    DetailedPlannedSection,
    DecomposedTask,
    EffortTable,
    FLAT_DAILY_RATE,
    FLAT_RATE_CURRENCY,
    GeneratedSection,
    HierarchicalOffer,
    OfferEffortRow,
    OfferPlan,
    OfferRevisionPatch,
    PlannedSection,
    SectionCoverageAudit,
    SimpleGeneratedSection,
    SimpleOfferPlan,
    TaskDecomposition,
    TaskEffortEstimation,
    render_offer,
)
from .offer_type import RequestedOfferType, resolve_offer_type
from .paths import LOGS_DIR
from .quality import demand_has_explicit_payment_terms, validate_draft
from .retrieval import MIN_PRECEDENT_SIMILARITY, find_precedents

LOG_FILE = LOGS_DIR / "generations_log.jsonl"
LOW_CONFIDENCE_THRESHOLD = MIN_PRECEDENT_SIMILARITY
RevisionApplicationError = _revision.RevisionApplicationError

# Keep established imports working while implementation lives in focused modules.
_normalize_decomposition = _effort_planning._normalize_decomposition
_decomposition_issues = _effort_planning._decomposition_issues
_effort_traceability_issues = _effort_planning._effort_traceability_issues
_apply_delivery_delays = _effort_planning._apply_delivery_delays
_normalize_plan = _composition._normalize_plan
_summarize_coverage = _composition._summarize_coverage
_explicit_uniform_task_price = _revision._explicit_uniform_task_price


def _format_precedents(precedents: list) -> str:
    if not precedents:
        return "(no precedent available)"
    blocks = []
    for precedent in precedents:
        offer = precedent.offer
        source = precedent.source_demande or {}
        requested = [str(value) for value in source.get("prestations_demandees") or []]
        implemented = [str(value) for value in offer.get("prestations_demandees") or []]
        line_tasks = [
            str(line.get("designation"))
            for line in offer.get("lignes") or []
            if isinstance(line, dict) and line.get("designation")
        ]
        task_lines = list(dict.fromkeys(implemented + line_tasks))[:15]
        source_lines = list(dict.fromkeys(requested))[:12]
        fallback = ""
        if not task_lines:
            fallback = f"\nExtrait technique: {(offer.get('contenu') or '')[:700]}"
        blocks.append(
            f"--- Precedent (similarity={precedent.score:.2f}, found via {precedent.matched_via}) ---\n"
            f"ID: {offer.get('document_id')}\n"
            f"Objet: {offer.get('objet')}\n"
            f"Besoin source:\n{chr(10).join('- ' + value for value in source_lines) or '- non disponible'}\n"
            f"Travaux historiques:\n{chr(10).join('- ' + value for value in task_lines) or '- non structures'}\n"
            f"{fallback}\n"
        )
    return "\n".join(blocks)


def _format_effort_reference() -> str:
    return _effort_planning._format_effort_reference(load_effort_reference)


def _enforce_fixed_package_values(
    effort_table: EffortTable | HierarchicalOffer,
) -> None:
    _effort_planning._enforce_fixed_package_values(
        effort_table,
        load_effort_reference,
    )


def _decompose_tasks(
    requirements: list[dict],
    scopes: list[str],
    precedent_text: str,
    target_solutions: list[str] | None = None,
    source_text: str | None = None,
) -> tuple[TaskDecomposition, list[str]]:
    return _effort_planning._decompose_tasks(
        requirements,
        scopes,
        precedent_text,
        target_solutions,
        source_text,
        generer_modele_structure,
    )


def _estimate_tasks(
    decomposition: TaskDecomposition,
    effort_reference_text: str,
    precedent_text: str,
    offer_type: str = "commercial",
) -> tuple[list[OfferEffortRow], list[str]]:
    return _effort_planning._estimate_tasks(
        decomposition,
        effort_reference_text,
        precedent_text,
        generer_modele_structure,
        load_effort_reference,
        offer_type,
    )


def _generate_section(
    section: PlannedSection,
    requirements_by_id: dict[str, str],
    systems: list[str],
    selected_format: str,
    previous_content: list[str] | None = None,
    decomposed_tasks: list[DecomposedTask] | None = None,
    source_text: str | None = None,
) -> tuple[GeneratedSection, SectionCoverageAudit]:
    return _composition._generate_section(
        section,
        requirements_by_id,
        systems,
        selected_format,
        previous_content,
        decomposed_tasks,
        source_text,
        generer_modele_structure,
    )


def _audit_section(
    generated: GeneratedSection,
    assigned: dict[str, str],
) -> SectionCoverageAudit:
    return _composition._audit_section(
        generated,
        assigned,
        generer_modele_structure,
    )


def _log(entry: dict) -> None:
    """Append one entry to the generation audit log."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    entry = {**entry, "timestamp": datetime.now(timezone.utc).isoformat()}
    with LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def generate_offer_from_demande(
    demande_text: str,
    categories_connues: list[str],
    format_offre: str | None = None,
    offer_type: RequestedOfferType = "auto",
    retrieval_documents: list[dict] | None = None,
    write_log: bool = True,
) -> dict:
    """Generate, validate, and render an offer from raw demande text."""
    log_entry = _log if write_log else lambda _entry: None
    demande_structuree = extraire_demande_structuree(demande_text, categories_connues)
    resolved_offer_type, offer_type_rationale = resolve_offer_type(
        demande_text, offer_type
    )
    if (
        offer_type == "auto"
        and format_offre is None
        and demande_structuree.get("format_offre") == "cahier_des_charges"
    ):
        resolved_offer_type = "technical"
        offer_type_rationale = [
            "La structure detaillee de la demande exige une offre technique",
            *[str(item) for item in demande_structuree.get("format_offre_signals") or []],
        ]
    if offer_type == "auto" and format_offre in FORMAT_INSTRUCTIONS:
        resolved_offer_type = (
            "technical" if format_offre == "cahier_des_charges" else "commercial"
        )
        offer_type_rationale = [
            "Ancien choix de format converti vers le type d'offre correspondant"
        ]
    demande_structuree["requested_offer_type"] = offer_type
    demande_structuree["resolved_offer_type"] = resolved_offer_type
    demande_structuree["offer_type_rationale"] = offer_type_rationale

    # Offer type is authoritative: technical replaces the former cahier-des-charges mode.
    selected_format = (
        "cahier_des_charges" if resolved_offer_type == "technical" else "simple"
    )
    demande_structuree["format_offre"] = selected_format
    demande_structuree["format_offre_signals"] = [
        f"type d'offre {resolved_offer_type}"
    ]

    if demande_structuree.get("valide") is not True:
        reason = demande_structuree.get(
            "raison", "le besoin decrit n'est pas assez precis."
        )
        log_entry({
            "input_excerpt": demande_text[:200],
            "result": "clarification_needed",
            "reason": reason,
        })
        return {
            "status": "clarification_needed",
            "message": (
                f"Impossible de generer une offre : {reason}\n\n"
                "Merci de fournir le texte complet de la demande, ou de deposer directement son PDF."
            ),
            "diagnostics": {"stage": "extraction", "issues": [str(reason)]},
            "demande_structuree": demande_structuree,
        }
    demande_structuree.setdefault("type", "demande")

    precedents = find_precedents(
        demande_structuree,
        k=3,
        documents=retrieval_documents,
    )
    best_score = precedents[0].score if precedents else 0.0
    confidence = "faible" if best_score < LOW_CONFIDENCE_THRESHOLD else "haute"
    effort_reference_text = _format_effort_reference()
    requirements = _requirements_with_ids(demande_structuree, demande_text)
    requirements_by_id = {
        requirement["id"]: _requirement_context(requirement)
        for requirement in requirements
    }
    requirements_text = "\n".join(
        f"- {requirement['id']}: {requirement['text']}"
        for requirement in requirements
    )
    precedent_text = _format_precedents(precedents)
    scopes = [
        str(scope) for scope in demande_structuree.get("perimetres_concernes") or []
    ]
    target_solutions = [
        str(solution) for solution in demande_structuree.get("solutions_cibles") or []
    ]
    task_decomposition, decomposition_issues = _decompose_tasks(
        requirements,
        scopes,
        precedent_text,
        target_solutions,
        demande_text,
    )
    if decomposition_issues:
        reason = "La decomposition technique reste incoherente apres correction automatique."
        log_entry({
            "input_excerpt": demande_text[:200],
            "result": "clarification_needed",
            "reason": reason,
            "decomposition_issues": decomposition_issues,
        })
        return {
            "status": "clarification_needed",
            "message": reason + " Merci de preciser le perimetre technique attendu.",
            "diagnostics": {"stage": "decomposition", "issues": decomposition_issues},
            "demande_structuree": demande_structuree,
        }

    plan_prompt = (
        f"Selected format: {selected_format}\n"
        f"Client: {demande_structuree.get('client')}\n"
        f"Object: {demande_structuree.get('objet')}\n"
        f"Systems: {', '.join(demande_structuree.get('systemes_concernes') or []) or '-'}\n"
        f"Scopes: {', '.join(scopes) or '-'}\n"
        f"Target solutions: {', '.join(target_solutions) or '-'}\n"
        f"Requirements:\n{requirements_text}\n\n"
        "Technical tasks to group into sections:\n"
        + "\n".join(
            f"- {task.task_id} [{task.nature}]: {task.designation}"
            for task in task_decomposition.tasks
        )
        + "\n\n"
        f"Relevant precedents:\n{precedent_text}"
    )
    plan_type = (
        DetailedOfferPlan
        if selected_format == "cahier_des_charges"
        else SimpleOfferPlan
    )
    plan = generer_modele_structure(
        plan_prompt,
        PLAN_SYSTEM_PROMPT.replace("French commercial offer", "French client offer")
        .replace("fresh commercial language", "professional proposal language")
        + FORMAT_INSTRUCTIONS[selected_format]
        + OFFER_TYPE_INSTRUCTIONS[resolved_offer_type],
        plan_type,
    )
    plan = _normalize_plan(plan, requirements, task_decomposition)
    internal_requirement_ids = [requirement["id"] for requirement in requirements]
    plan.objet = _remove_internal_ids(
        _normalize_offer_object(plan.objet),
        internal_requirement_ids,
    )
    if (
        resolved_offer_type == "technical"
        and _normalize_label(plan.objet) == "proposition commerciale"
    ):
        plan.objet = str(demande_structuree.get("objet") or "Offre technique")
    plan.salutation = "Monsieur le Directeur General,"
    plan.introduction = [
        _remove_internal_ids(paragraph, internal_requirement_ids)
        for paragraph in _clean_introduction(
            plan.introduction,
            plan.objet,
            demande_text,
        )
    ]

    normalized_demande = _normalized_demande_text(demande_structuree)
    plan.include_financial_section = resolved_offer_type == "technical" and any(
        phrase in normalized_demande
        for phrase in (
            "offre financiere", "offre commerciale", "cout", "prix", "budget", "montant"
        )
    )
    if not demand_has_explicit_payment_terms(demande_structuree):
        plan.payment_conditions = []
    if resolved_offer_type == "commercial":
        plan.payment_conditions = []

    systems = [
        str(system) for system in demande_structuree.get("systemes_concernes") or []
    ]
    generated_results = []
    previous_content = []
    for section in plan.sections:
        result = _generate_section(
            section,
            requirements_by_id,
            systems,
            selected_format,
            previous_content,
            task_decomposition.tasks,
            demande_text,
        )
        generated_results.append(result)
        previous_content.extend(result[0].paragraphs)
        previous_content.extend(getattr(result[0], "bullet_points", []))
    generated_sections = [result[0] for result in generated_results]
    section_audits = [result[1] for result in generated_results]
    requirement_coverage = _summarize_coverage(
        requirements,
        section_audits,
        task_decomposition,
    )
    effort_rows, estimation_issues = _estimate_tasks(
        task_decomposition,
        effort_reference_text,
        precedent_text,
        offer_type=resolved_offer_type,
    )
    if estimation_issues:
        reason = "L'estimation ne couvre pas toutes les taches techniques apres correction automatique."
        log_entry({
            "input_excerpt": demande_text[:200],
            "result": "clarification_needed",
            "reason": reason,
            "estimation_issues": estimation_issues,
        })
        return {
            "status": "clarification_needed",
            "message": reason,
            "diagnostics": {"stage": "estimation", "issues": estimation_issues},
            "demande_structuree": demande_structuree,
        }
    effort_table = EffortTable(rows=effort_rows)
    _enforce_fixed_package_values(effort_table)
    _apply_delivery_delays(effort_table.rows)
    requirement_coverage["task_decomposition"] = task_decomposition.model_dump()
    requirement_coverage["decomposition_issues"] = decomposition_issues
    requirement_coverage["estimation_issues"] = estimation_issues

    structured_offer = HierarchicalOffer(
        objet=plan.objet,
        salutation=plan.salutation,
        introduction=plan.introduction,
        systemes_concernes=systems,
        sections=[
            AssembledSection(
                section_id=planned.section_id,
                title=planned.title,
                paragraphs=generated.paragraphs,
                bullet_points=getattr(generated, "bullet_points", []),
                level=getattr(planned, "level", 1),
                covered_requirement_ids=generated.covered_requirement_ids,
            )
            for planned, generated in zip(plan.sections, generated_sections)
        ],
        effort_rows=effort_table.rows,
        requested_offer_type=offer_type,
        resolved_offer_type=resolved_offer_type,
        offer_type_rationale=offer_type_rationale,
        task_decomposition=task_decomposition,
        include_financial_section=plan.include_financial_section,
        payment_conditions=plan.payment_conditions,
    )
    draft_text = render_offer(
        structured_offer,
        daily_rate=FLAT_DAILY_RATE,
        currency=FLAT_RATE_CURRENCY,
        detailed=selected_format == "cahier_des_charges",
    )
    quality = validate_draft(
        draft_text,
        demande_structuree,
        structured_offer.model_dump(),
        requirement_coverage,
    )
    if quality["blocking_warnings"]:
        reason = "La generation contient encore des incoherences bloquantes apres verification."
        log_entry({
            "input_excerpt": demande_text[:200],
            "result": "clarification_needed",
            "reason": reason,
            "blocking_warnings": quality["blocking_warnings"],
        })
        return {
            "status": "clarification_needed",
            "message": reason + " Merci de preciser les exigences concernees.",
            "diagnostics": {
                "stage": "quality",
                "issues": quality["blocking_warnings"],
            },
            "demande_structuree": demande_structuree,
        }

    log_entry({
        "input_excerpt": demande_text[:200],
        "result": "draft_generated",
        "confidence": confidence,
        "precedents_used": [precedent.offer.get("document_id") for precedent in precedents],
        "effort_catalogue_used": effort_reference_text,
        "compliance_rate": quality["compliance_rate"],
        "quality": quality,
        "format_offre": selected_format,
        "offer_type": resolved_offer_type,
        "offer_structure": structured_offer.model_dump(),
        "requirement_coverage": requirement_coverage,
    })
    return {
        "status": "draft_generated",
        "draft_text": draft_text,
        "confidence": confidence,
        "precedents": precedents,
        "demande_structuree": demande_structuree,
        "source_text": demande_text,
        "quality": quality,
        "format_offre": selected_format,
        "requested_offer_type": offer_type,
        "resolved_offer_type": resolved_offer_type,
        "offer_type_rationale": offer_type_rationale,
        "offer_structure": structured_offer.model_dump(),
        "offer_plan": plan.model_dump(),
        "requirement_coverage": requirement_coverage,
    }


def revise_offer(
    current_structure: dict,
    instruction: str,
    demande_structuree: dict,
    source_text: str | None = None,
) -> tuple[dict, str, dict]:
    return _revision.revise_offer(
        current_structure,
        instruction,
        demande_structuree,
        source_text,
        generate_model=generer_modele_structure,
    )
