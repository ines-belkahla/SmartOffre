"""Offer planning, section generation, and requirement coverage auditing."""
from collections.abc import Callable

from .generation_prompts import (
    FORMAT_INSTRUCTIONS,
    OFFER_TYPE_INSTRUCTIONS,
    SECTION_AUDIT_SYSTEM_PROMPT,
    SECTION_SYSTEM_PROMPT,
)
from .generation_text import (
    _copies_source_text,
    _internal_ids_in_text,
    _normalize_label,
    _remove_internal_ids,
    _starts_with_stock_opening,
    _strip_stock_opening,
)
from .llm_client import generer_modele_structure
from .offer_structure import (
    DecomposedTask,
    DetailedGeneratedSection,
    DetailedOfferPlan,
    DetailedPlannedSection,
    GeneratedSection,
    OfferPlan,
    PlannedSection,
    SectionCoverageAudit,
    SimpleGeneratedSection,
    SimpleOfferPlan,
    TaskDecomposition,
)


def _normalize_plan(
    plan: OfferPlan,
    requirements: list[dict[str, str]],
    decomposition: TaskDecomposition | None = None,
) -> OfferPlan:
    """Drop unknown IDs and add a section for requirements the plan omitted."""
    known_ids = {requirement["id"] for requirement in requirements}
    tasks_by_id = {
        task.task_id: task
        for task in (decomposition.tasks if decomposition is not None else [])
    }
    normalized_sections = []
    section_type = (
        DetailedPlannedSection if isinstance(plan, DetailedOfferPlan) else PlannedSection
    )
    assigned_ids = set()
    assigned_task_ids = set()
    for section in plan.sections:
        task_ids = [
            task_id for task_id in section.task_ids
            if task_id in tasks_by_id and task_id not in assigned_task_ids
        ]
        task_ids = list(dict.fromkeys(task_ids))
        requirement_ids = [
            requirement_id
            for requirement_id in section.requirement_ids
            if requirement_id in known_ids
            and (
                not isinstance(plan, SimpleOfferPlan)
                or requirement_id not in assigned_ids
            )
        ]
        for task_id in task_ids:
            for requirement_id in tasks_by_id[task_id].requirement_ids:
                if requirement_id in known_ids and requirement_id not in requirement_ids:
                    requirement_ids.append(requirement_id)
        requirement_ids = list(dict.fromkeys(requirement_ids))
        if not requirement_ids:
            continue
        assigned_ids.update(requirement_ids)
        assigned_task_ids.update(task_ids)
        title = _normalize_label(section.title)
        requested_level = getattr(section, "level", 1)
        level = 1 if not normalized_sections else min(
            requested_level,
            getattr(normalized_sections[-1], "level", 1) + 1,
        )
        existing = next(
            (
                item for item in normalized_sections
                if _normalize_label(item.title) == title
                and getattr(item, "level", 1) == level
            ),
            None,
        )
        if existing is not None:
            existing.requirement_ids.extend(requirement_ids)
            existing.task_ids.extend(
                task_id for task_id in task_ids if task_id not in existing.task_ids
            )
            continue
        section_data = {
            "section_id": f"S{len(normalized_sections) + 1}",
            "title": _remove_internal_ids(section.title, list(known_ids)),
            "requirement_ids": requirement_ids,
            "task_ids": task_ids,
        }
        if section_type is DetailedPlannedSection:
            section_data["level"] = level
        normalized_sections.append(section_type(**section_data))

    missing_ids = [
        requirement["id"]
        for requirement in requirements
        if requirement["id"] not in assigned_ids
    ]
    if missing_ids:
        max_sections = 1 if isinstance(plan, SimpleOfferPlan) else 25
        if isinstance(plan, SimpleOfferPlan) and normalized_sections:
            last = normalized_sections[-1]
            normalized_sections[-1] = last.model_copy(update={
                "requirement_ids": last.requirement_ids + missing_ids,
            })
        elif len(normalized_sections) >= max_sections:
            last = normalized_sections[-1]
            normalized_sections[-1] = last.model_copy(update={
                "title": "Exigences complementaires",
                "requirement_ids": last.requirement_ids + missing_ids,
            })
        else:
            normalized_sections.append(section_type(
                section_id=f"S{len(normalized_sections) + 1}",
                title="Exigences complementaires",
                requirement_ids=missing_ids,
                **({"level": 1} if section_type is DetailedPlannedSection else {}),
            ))
    if not normalized_sections:
        normalized_sections = [section_type(
            section_id="S1",
            title="Solution proposee",
            requirement_ids=[requirement["id"] for requirement in requirements],
            **({"level": 1} if section_type is DetailedPlannedSection else {}),
        )]
    if isinstance(plan, SimpleOfferPlan):
        all_ids = [
            requirement["id"] for requirement in requirements
            if requirement["id"] in assigned_ids or requirement["id"] in missing_ids
        ]
        normalized_sections = [PlannedSection(
            section_id="S1",
            title="Perimetre de la prestation",
            requirement_ids=all_ids,
            task_ids=list(tasks_by_id),
        )]
    elif len(normalized_sections) < 2 and len(tasks_by_id) >= 2:
        all_tasks = list(tasks_by_id.values())
        split = max(1, len(all_tasks) // 2)
        first_group, second_group = all_tasks[:split], all_tasks[split:]

        def section_for(
            title: str,
            tasks: list[DecomposedTask],
            index: int,
        ) -> PlannedSection:
            return DetailedPlannedSection(
                section_id=f"S{index}",
                title=title,
                requirement_ids=list(dict.fromkeys(
                    requirement_id
                    for task in tasks
                    for requirement_id in task.requirement_ids
                )),
                task_ids=[task.task_id for task in tasks],
                level=1,
            )

        def group_title(tasks: list[DecomposedTask], fallback: str) -> str:
            natures = list(dict.fromkeys(task.nature for task in tasks))
            return " et ".join(natures[:2]) or fallback

        normalized_sections = [
            section_for(group_title(first_group, "Premier volet"), first_group, 1),
            section_for(group_title(second_group, "Second volet"), second_group, 2),
        ]
    return plan.model_copy(update={"sections": normalized_sections})


def _generate_section(
    section: PlannedSection,
    requirements_by_id: dict[str, str],
    systems: list[str],
    selected_format: str,
    previous_content: list[str] | None = None,
    decomposed_tasks: list[DecomposedTask] | None = None,
    source_text: str | None = None,
    generate_model: Callable = generer_modele_structure,
) -> tuple[GeneratedSection, SectionCoverageAudit]:
    assigned = {
        requirement_id: requirements_by_id[requirement_id]
        for requirement_id in section.requirement_ids
    }
    base_prompt = (
        f"Section ID: {section.section_id}\n"
        f"Section title: {section.title}\n"
        f"Systems: {', '.join(systems) or '-'}\n"
        "Assigned requirements:\n"
        + "\n".join(f"- {key}: {value}" for key, value in assigned.items())
    )
    relevant_tasks = [
        task for task in decomposed_tasks or []
        if (
            task.task_id in section.task_ids
            if section.task_ids
            else any(requirement_id in assigned for requirement_id in task.requirement_ids)
        )
    ]
    if relevant_tasks:
        base_prompt += (
            "\n\nValidated implementation activities to describe concretely:\n"
            + "\n".join(
                f"- {task.designation}: {task.resultat_attendu}"
                for task in relevant_tasks
            )
        )
    if previous_content:
        base_prompt += (
            "\n\nContent already written in other sections; do not repeat it:\n"
            + "\n".join(previous_content)[-1600:]
        )
    generated = None
    audit = None
    leaked_ids: list[str] = []
    style_issues: list[str] = []
    for attempt in range(3):
        prompt = base_prompt
        if attempt and (audit is not None or leaked_ids or style_issues):
            feedback = []
            if audit is not None and audit.missing_requirement_ids:
                feedback.append(
                    "Missing IDs: "
                    + ", ".join(audit.missing_requirement_ids)
                    + ". Cover them by describing their actual content, not their IDs: "
                    + ", ".join(audit.missing_requirement_ids)
                )
            if leaked_ids:
                feedback.append(
                    "Remove these internal IDs from all client-facing prose and bullets: "
                    + ", ".join(leaked_ids)
                )
            feedback.extend(style_issues)
            prompt += "\nCorrect these independent audit findings:\n- " + "\n- ".join(feedback)
        section_type = (
            DetailedGeneratedSection
            if selected_format == "cahier_des_charges"
            else SimpleGeneratedSection
        )
        generated = generate_model(
            prompt,
            SECTION_SYSTEM_PROMPT.replace(
                "French commercial offer", "French client offer"
            )
            + FORMAT_INSTRUCTIONS[selected_format]
            + OFFER_TYPE_INSTRUCTIONS[
                "technical" if selected_format == "cahier_des_charges" else "commercial"
            ],
            section_type,
            num_ctx=4096,
            num_predict=1800,
            retry_num_predict=2500,
        )
        generated.section_id = section.section_id
        generated_content = list(generated.paragraphs)
        generated_content.extend(getattr(generated, "bullet_points", []))
        leaked_ids = _internal_ids_in_text(generated_content, list(assigned))
        style_issues = []
        if any(_starts_with_stock_opening(value) for value in generated_content):
            style_issues.append(
                "Replace generic openings such as 'Pour repondre a vos besoins' "
                "with direct functional or technical statements."
            )
        if any(_copies_source_text(value, source_text) for value in generated_content):
            style_issues.append(
                "Do not reproduce the demand letter or long source passages; describe "
                "only the concrete implementation scope in proposal language."
            )
        audit = _audit_section(generated, assigned, generate_model)
        generated.covered_requirement_ids = audit.covered_requirement_ids
        if not audit.missing_requirement_ids and not leaked_ids and not style_issues:
            return generated, audit

    assert generated is not None and audit is not None
    if leaked_ids:
        generated.paragraphs = [
            _remove_internal_ids(paragraph, leaked_ids)
            for paragraph in generated.paragraphs
        ]
        if isinstance(generated, DetailedGeneratedSection):
            generated.bullet_points = [
                _remove_internal_ids(item, leaked_ids)
                for item in generated.bullet_points
            ]
    fallback = (
        "Les travaux couvrent "
        + ", ".join(task.designation for task in relevant_tasks[:3])
        + "."
        if relevant_tasks
        else f"Cette section precise le perimetre de {section.title}."
    )
    generated.paragraphs = [
        fallback
        if _copies_source_text(paragraph, source_text)
        else (_strip_stock_opening(paragraph) or fallback)
        for paragraph in generated.paragraphs
    ]
    if isinstance(generated, DetailedGeneratedSection):
        cleaned_bullets = []
        for task_index, item in enumerate(generated.bullet_points):
            if _copies_source_text(item, source_text):
                replacement = (
                    relevant_tasks[task_index].resultat_attendu
                    if task_index < len(relevant_tasks)
                    else fallback
                )
            else:
                replacement = _strip_stock_opening(item) or fallback
            cleaned_bullets.append(replacement)
        generated.bullet_points = cleaned_bullets
    return generated, audit


def _audit_section(
    generated: GeneratedSection,
    assigned: dict[str, str],
    generate_model: Callable = generer_modele_structure,
) -> SectionCoverageAudit:
    prompt = (
        "Assigned requirements:\n"
        + "\n".join(f"- {key}: {value}" for key, value in assigned.items())
        + "\n\nGenerated section:\n"
        + "\n".join(
            list(generated.paragraphs) + getattr(generated, "bullet_points", [])
        )
    )
    raw_audit = generate_model(
        prompt,
        SECTION_AUDIT_SYSTEM_PROMPT
        + " Also list any concrete claim not supported by the assigned requirements "
        "in unsupported_claims. Return an empty list when every claim is supported.",
        SectionCoverageAudit,
        num_ctx=4096,
        num_predict=1000,
        retry_num_predict=1500,
    )
    assigned_ids = list(assigned)
    covered = [
        requirement_id
        for requirement_id in raw_audit.covered_requirement_ids
        if requirement_id in assigned
    ]
    covered = list(dict.fromkeys(covered))
    return raw_audit.model_copy(update={
        "covered_requirement_ids": covered,
        "missing_requirement_ids": [
            requirement_id for requirement_id in assigned_ids
            if requirement_id not in covered
        ],
        "unsupported_claims": list(dict.fromkeys(raw_audit.unsupported_claims)),
    })


def _summarize_coverage(
    requirements: list[dict[str, str]],
    audits: list[SectionCoverageAudit],
    decomposition: TaskDecomposition | None = None,
) -> dict:
    section_covered_ids = list(dict.fromkeys(
        requirement_id
        for audit in audits
        for requirement_id in audit.covered_requirement_ids
    ))
    task_covered_ids = list(dict.fromkeys(
        requirement_id
        for task in (decomposition.tasks if decomposition is not None else [])
        for requirement_id in task.requirement_ids
    ))
    excluded_ids = (
        decomposition.excluded_requirement_ids if decomposition is not None else []
    )
    covered_ids = list(dict.fromkeys(section_covered_ids + excluded_ids))
    return {
        "total": len(requirements),
        "covered": len(covered_ids),
        "covered_ids": covered_ids,
        "section_covered_ids": section_covered_ids,
        "task_covered_ids": task_covered_ids,
        "missing_ids": [
            requirement["id"] for requirement in requirements
            if requirement["id"] not in covered_ids
        ],
        "unsupported_claims": list(dict.fromkeys(
            claim for audit in audits for claim in audit.unsupported_claims
        )),
        "sections": [audit.model_dump() for audit in audits],
    }
