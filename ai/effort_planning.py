"""Task decomposition, effort estimation, and delivery scheduling."""
from collections.abc import Callable

from .effort_reference import load_effort_reference, load_profiles
from .generation_prompts import EFFORT_SYSTEM_PROMPT, TASK_DECOMPOSITION_SYSTEM_PROMPT
from .generation_text import _normalize_label, _requirement_context
from .llm_client import generer_modele_structure
from .offer_structure import (
    DecomposedTask,
    EffortTable,
    HierarchicalOffer,
    OfferEffortRow,
    TaskDecomposition,
    TaskEffortEstimation,
)
from .scheduling import delivery_delay_label

_ADMINISTRATIVE_TASK_PREFIXES = (
    "proposition ", "proposer ", "offre de", "preparation de l offre",
    "preparer l offre", "transmission de", "transmettre ",
)
_VAGUE_TASK_DESIGNATIONS = (
    "mise en place de la solution", "implementation de la solution",
    "realisation de la solution", "handover du projet a la maintenance",
)
_ADMINISTRATIVE_REQUIREMENT_PHRASES = (
    "fournir une offre", "offre financiere", "offre technique",
    "proposer les delais", "preciser les delais",
)

_TECHNICAL_PROFILE_RULES = (
    ("SECURITY", ("secur", "authent", "chiffr")),
    ("DBE", ("base de donne", "database", "sql", "table", "procedure stock")),
    ("QA", ("test", "recette", "qualite", "non regression")),
    ("DEVOPS", ("deploi", "livraison", "package", "pipeline", "devops")),
    ("INFRA", ("infrastructure", "serveur", "environnement", "reseau")),
    ("ARCH", ("architecture", "conception solution")),
    ("INTEGRATION", ("api", "integration", "interface", "gateway", "echange")),
    ("METIER", ("fonctionnel", "metier", "formation", "regle de gestion")),
    ("PM", ("pilotage", "coordination", "gestion de projet")),
)


def _profile_for_text(value: str, offer_type: str):
    profiles = [profile for profile in load_profiles() if profile.active]
    by_code = {profile.code: profile for profile in profiles}
    commercial_default = next(
        (profile for profile in profiles if profile.default_for_commercial), None
    )
    if commercial_default is None:
        raise ValueError("No active commercial-default profile is configured")
    if offer_type == "commercial":
        return commercial_default
    label = _normalize_label(value)
    for code, keywords in _TECHNICAL_PROFILE_RULES:
        if code in by_code and any(keyword in label for keyword in keywords):
            return by_code[code]
    return by_code.get("DEV", commercial_default)


def _fixed_package_applies(task: DecomposedTask, package_label: str) -> bool:
    task_text = _normalize_label(
        f"{task.nature} {task.designation} {task.resultat_attendu}"
    )
    package_rules = {
        "adaptation et integration d une application externe": (
            "application externe", "adaptation", "integration"
        ),
        "gateway api ou web service complete": ("gateway", "api", "web service"),
        "securisation des echanges api": ("secur", "authent", "chiffr"),
        "tests d integration et recette technique": ("test", "recette"),
        "deploiement et mise en production": ("deploi", "mise en production"),
        "formation et transfert de competences": ("formation", "transfert"),
        "assistance au demarrage": ("assistance", "demarrage"),
    }
    keywords = package_rules.get(_normalize_label(package_label), ())
    return bool(keywords) and any(keyword in task_text for keyword in keywords)


def _is_administrative_requirement(value: str) -> bool:
    normalized = _normalize_label(value)
    return normalized.startswith(_ADMINISTRATIVE_TASK_PREFIXES) or any(
        phrase in normalized for phrase in _ADMINISTRATIVE_REQUIREMENT_PHRASES
    )


def _task_designation_issue(
    designation: str,
    nature: str | None = None,
    source_requirements: str = "",
) -> str | None:
    normalized = _normalize_label(designation)
    normalized_nature = _normalize_label(nature)
    if normalized_nature in {
        "administration", "administratif", "commercial", "offre commerciale",
    }:
        return "tache administrative ou commerciale"
    if normalized.startswith(_ADMINISTRATIVE_TASK_PREFIXES):
        return "designation administrative"
    if any(
        phrase in normalized
        for phrase in (
            "devis financier", "estimation des jours homme", "estimation j h",
            "delais proposes", "delai propose", "exclusion des exigences",
            "planification des delais", "estimation des delais",
            "calendrier de realisation", "calendrier de projet",
            "planification du projet", "preparation du calendrier",
        )
    ):
        return "tache administrative ou commerciale"
    if (
        normalized in {"developpement de la solution", "developper la solution"}
        or normalized.startswith("developpement de la solution ")
    ) and "develop" not in _normalize_label(source_requirements):
        return "developpement sur mesure non demande"
    if (
        "cahier des charges" in normalized
        and "cahier des charges" not in _normalize_label(source_requirements)
    ):
        return "livrable non demande"
    if normalized in _VAGUE_TASK_DESIGNATIONS:
        return "activite trop vague"
    if len(normalized.split()) < 2:
        return "designation trop vague"
    return None


def _format_effort_reference(
    reference_loader: Callable = load_effort_reference,
) -> str:
    """Format the complete internal effort-reference catalogue for the model."""
    lines = []
    for row in reference_loader():
        if row.duree_par_unite is None:
            continue
        basis = "forfait fixe total" if row.forfait_fixe else "jour(s) par unite"
        lines.append(f"- {row.categorie} / {row.objet}: {row.duree_par_unite} {basis}")
    if not lines:
        return ""
    return (
        "Internal effort reference catalogue. Fixed packages are provisional "
        "standard totals; all other rows are per-unit estimates:\n"
        + "\n".join(lines)
    )


def _enforce_fixed_package_values(
    effort_table: EffortTable | HierarchicalOffer,
    reference_loader: Callable = load_effort_reference,
) -> None:
    """Replace model-entered J/H with the selected package's configured total."""
    packages = [
        row for row in reference_loader()
        if row.forfait_fixe and row.duree_par_unite is not None
    ]
    rows = (
        effort_table.effort_rows
        if isinstance(effort_table, HierarchicalOffer)
        else effort_table.rows
    )
    for index, effort_row in enumerate(rows):
        designation = _normalize_label(effort_row.designation)
        match = next(
            (
                package for package in packages
                if _normalize_label(package.objet) == designation
            ),
            None,
        )
        if match is not None:
            rows[index] = OfferEffortRow.model_validate({
                **effort_row.model_dump(),
                "jours_homme": match.duree_par_unite,
                "delai": None,
                "estimation_basis": "catalogue",
            })


def _normalize_decomposition(
    decomposition: TaskDecomposition,
    requirements: list[dict],
    original_source: str | None = None,
) -> TaskDecomposition:
    """Keep traceability IDs valid and merge exact duplicate activities."""
    known = {requirement["id"]: requirement["text"] for requirement in requirements}
    known_ids = set(known)
    tasks: list[DecomposedTask] = []
    by_designation: dict[str, DecomposedTask] = {}
    automatically_excluded_ids: list[str] = []
    for raw_task in decomposition.tasks:
        requirement_ids = list(dict.fromkeys(
            requirement_id for requirement_id in raw_task.requirement_ids
            if requirement_id in known_ids
        ))
        if not requirement_ids:
            continue
        key = _normalize_label(raw_task.designation)
        existing = by_designation.get(key)
        if existing is not None:
            existing.requirement_ids = list(dict.fromkeys(
                existing.requirement_ids + requirement_ids
            ))
            continue
        task = raw_task.model_copy(update={
            "task_id": f"T{len(tasks) + 1}",
            "requirement_ids": requirement_ids,
        })
        issue = _task_designation_issue(
            task.designation,
            task.nature,
            " ".join(str(known.get(item, "")) for item in requirement_ids),
        )
        if issue in {"designation administrative", "tache administrative ou commerciale"} and all(
            _is_administrative_requirement(str(known.get(item, "")))
            for item in requirement_ids
        ):
            automatically_excluded_ids.extend(requirement_ids)
            continue
        tasks.append(task)
        by_designation[key] = task
    coverage_counts = {
        requirement_id: sum(
            requirement_id in task.requirement_ids for task in tasks
        )
        for requirement_id in known_ids
    }
    filtered_tasks = []
    for task in tasks:
        source_requirements = original_source or " ".join(
            str(next(
                (
                    requirement["text"] for requirement in requirements
                    if requirement["id"] == requirement_id
                ),
                "",
            ))
            for requirement_id in task.requirement_ids
        )
        if (
            _task_designation_issue(task.designation, task.nature, source_requirements)
            and all(coverage_counts[requirement_id] > 1 for requirement_id in task.requirement_ids)
        ):
            for requirement_id in task.requirement_ids:
                coverage_counts[requirement_id] -= 1
            continue
        filtered_tasks.append(task)
    tasks = list(filtered_tasks)
    covered_before_fallback = {
        requirement_id for task in tasks for requirement_id in task.requirement_ids
    }
    excluded_before_fallback = {
        requirement_id
        for requirement_id in decomposition.excluded_requirement_ids
        if requirement_id in known_ids
    }
    for requirement_id, requirement_text in known.items():
        if requirement_id in covered_before_fallback or requirement_id in excluded_before_fallback:
            continue
        if _is_administrative_requirement(str(requirement_text)):
            automatically_excluded_ids.append(requirement_id)
            continue
        if len(tasks) < 30:
            tasks.append(DecomposedTask(
                task_id=f"T{len(tasks) + 1}",
                designation=str(requirement_text),
                nature="Mise en oeuvre",
                requirement_ids=[requirement_id],
                resultat_attendu="Exigence technique mise en oeuvre et vérifiée",
            ))
        elif tasks:
            tasks[-1] = tasks[-1].model_copy(update={
                "requirement_ids": list(dict.fromkeys(
                    tasks[-1].requirement_ids + [requirement_id]
                ))
            })
        covered_before_fallback.add(requirement_id)
    tasks = [
        task.model_copy(update={"task_id": f"T{index}"})
        for index, task in enumerate(tasks, start=1)
    ]
    covered_ids = {
        requirement_id for task in tasks for requirement_id in task.requirement_ids
    }
    excluded_ids = list(dict.fromkeys(
        requirement_id
        for requirement_id in (
            decomposition.excluded_requirement_ids + automatically_excluded_ids
        )
        if requirement_id in known_ids and requirement_id not in covered_ids
    ))
    if not tasks:
        return decomposition
    return TaskDecomposition(tasks=tasks, excluded_requirement_ids=excluded_ids)


def _decomposition_issues(
    decomposition: TaskDecomposition,
    requirements: list[dict],
    original_source: str | None = None,
) -> list[str]:
    known = {requirement["id"]: requirement["text"] for requirement in requirements}
    addressed = set(decomposition.excluded_requirement_ids)
    issues = []
    for task in decomposition.tasks:
        addressed.update(task.requirement_ids)
        designation = _normalize_label(task.designation)
        source_requirements = original_source or " ".join(
            known.get(requirement_id, "") for requirement_id in task.requirement_ids
        )
        designation_issue = _task_designation_issue(
            task.designation,
            task.nature,
            source_requirements,
        )
        if designation_issue:
            issues.append(f"{task.task_id}: {designation_issue}")
    tasks_by_requirement = {
        requirement_id: [
            task for task in decomposition.tasks
            if requirement_id in task.requirement_ids
        ]
        for requirement_id in known
    }
    missing = [requirement_id for requirement_id in known if requirement_id not in addressed]
    if missing:
        issues.append("Exigences sans tache ni exclusion: " + ", ".join(missing))
    if not decomposition.tasks:
        issues.append("Aucune tache technique concrete generee")
    return list(dict.fromkeys(issues))


def _decompose_tasks(
    requirements: list[dict],
    scopes: list[str],
    precedent_text: str,
    target_solutions: list[str] | None = None,
    source_text: str | None = None,
    generate_model: Callable = generer_modele_structure,
) -> tuple[TaskDecomposition, list[str]]:
    requirements_text = "\n".join(
        f"- {item['id']}: {_requirement_context(item)}" for item in requirements
    )
    base_prompt = (
        f"Perimetres concernes: {', '.join(scopes) or '-'}\n"
        f"Solutions cibles a construire: {', '.join(target_solutions or []) or '-'}\n"
        f"Exigences source:\n{requirements_text}\n\n"
        f"Texte source original:\n{(source_text or '-')[:6000]}\n\n"
        f"Exemples historiques semantiquement proches:\n{precedent_text}"
    )
    decomposition = None
    issues: list[str] = []
    for attempt in range(2):
        prompt = base_prompt
        if attempt:
            prompt += (
                "\n\nCorriger tous ces problemes de decomposition sans recopier les exigences:\n- "
                + "\n- ".join(issues)
            )
        decomposition = generate_model(
            prompt,
            TASK_DECOMPOSITION_SYSTEM_PROMPT,
            TaskDecomposition,
            num_ctx=8192,
            num_predict=3200,
            retry_num_predict=4200,
        )
        decomposition = _normalize_decomposition(decomposition, requirements, source_text)
        issues = _decomposition_issues(decomposition, requirements, source_text)
        if not issues:
            break
    assert decomposition is not None
    return decomposition, issues


def _estimate_tasks(
    decomposition: TaskDecomposition,
    effort_reference_text: str,
    precedent_text: str,
    generate_model: Callable = generer_modele_structure,
    reference_loader: Callable = load_effort_reference,
    offer_type: str = "commercial",
) -> tuple[list[OfferEffortRow], list[str]]:
    task_text = "\n".join(
        f"- {task.task_id} [{task.nature}] {task.designation}; resultat: {task.resultat_attendu}"
        for task in decomposition.tasks
    )
    base_prompt = (
        f"Taches validees:\n{task_text}\n\n"
        f"Exemples historiques pertinents:\n{precedent_text}\n\n"
        + (effort_reference_text or "Aucun catalogue interne applicable.")
    )
    known_ids = {task.task_id for task in decomposition.tasks}
    estimation = None
    issues: list[str] = []
    for attempt in range(2):
        prompt = base_prompt
        if attempt:
            prompt += "\n\nCorriger l'estimation:\n- " + "\n- ".join(issues)
        estimation = generate_model(
            prompt,
            EFFORT_SYSTEM_PROMPT
            + " Explain the internal J/H choice briefly in estimation_explanation.",
            TaskEffortEstimation,
            num_ctx=8192,
            num_predict=2800,
            retry_num_predict=3800,
        )
        by_id = {
            item.task_id: item for item in estimation.estimates
            if item.task_id in known_ids
        }
        missing = [task.task_id for task in decomposition.tasks if task.task_id not in by_id]
        duplicates = [
            task_id for task_id in known_ids
            if sum(item.task_id == task_id for item in estimation.estimates) > 1
        ]
        issues = []
        if missing:
            issues.append("Estimations manquantes: " + ", ".join(missing))
        if duplicates:
            issues.append("Estimations dupliquees: " + ", ".join(duplicates))
        if not issues:
            break
    assert estimation is not None
    by_id = {
        item.task_id: item for item in estimation.estimates
        if item.task_id in known_ids
    }
    fixed_packages = {
        _normalize_label(row.objet): row
        for row in reference_loader()
        if row.forfait_fixe and row.duree_par_unite is not None
    }
    rows = []
    for task in decomposition.tasks:
        estimate = by_id.get(task.task_id)
        if estimate is None:
            continue
        fixed_package = fixed_packages.get(_normalize_label(estimate.reference_designation))
        if fixed_package is not None and not _fixed_package_applies(
            task, fixed_package.objet
        ):
            fixed_package = None
        fixed_value = fixed_package.duree_par_unite if fixed_package is not None else None
        profile = _profile_for_text(
            f"{task.nature} {task.designation} {task.resultat_attendu}", offer_type
        )
        profile_code = profile.code
        reference_designation = (
            estimate.reference_designation if fixed_value is not None else None
        )
        estimation_explanation = estimate.estimation_explanation or (
            f"Valeur du catalogue interne : {reference_designation}"
            if reference_designation
            else "Estimation interne selon la nature et le resultat attendu de la tache"
        )
        rows.append(OfferEffortRow.model_validate({
            "nature": task.nature,
            "designation": task.designation,
            "task_ids": [task.task_id],
            "estimation_basis": "catalogue" if fixed_value is not None else "general_knowledge",
            "profile_code": profile_code,
            "profile_explanation": f"{profile.name} : {profile.description}",
            "estimation_explanation": estimation_explanation,
            "reference_designation": reference_designation,
            "jours_homme": fixed_value if fixed_value is not None else estimate.jours_homme,
            "delai": None,
        }))
    return rows, issues


def _apply_delivery_delays(
    rows: list[OfferEffortRow],
) -> None:
    for row in rows:
        row.delai = delivery_delay_label(row.jours_homme)


def _effort_traceability_issues(
    rows: list[OfferEffortRow],
    decomposition: TaskDecomposition | None,
) -> list[str]:
    if decomposition is None:
        return []
    tasks = {task.task_id: task for task in decomposition.tasks}
    covered = set()
    issues = []
    for index, row in enumerate(rows, start=1):
        known_ids = [task_id for task_id in row.task_ids if task_id in tasks]
        covered.update(known_ids)
        if not known_ids:
            issues.append(f"Ligne {index}: aucune tache technique source associee")
            continue
        if len(known_ids) == 1:
            expected = tasks[known_ids[0]].designation
            if _normalize_label(row.designation) != _normalize_label(expected):
                issues.append(f"Ligne {index}: designation differente de la tache {known_ids[0]}")
    missing = [task_id for task_id in tasks if task_id not in covered]
    if missing:
        issues.append("Taches sans estimation: " + ", ".join(missing))
    return issues
