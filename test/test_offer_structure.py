import pytest

from ai.generate import _normalize_offer_object
from pydantic import ValidationError

from ai.effort_reference import load_effort_reference
from ai import generate
from ai.generate import (
    _clean_introduction,
    _enforce_fixed_package_values,
    _decomposition_issues,
    _decompose_tasks,
    _estimate_tasks,
    _effort_traceability_issues,
    _format_effort_reference,
    _generate_section,
    _normalize_decomposition,
    _normalize_plan,
    _requirements_with_ids,
    _summarize_coverage,
    RevisionApplicationError,
)
from ai.offer_structure import FLAT_DAILY_RATE, render_offer
from ai.quality import validate_draft
from ai.offer_structure import (
    DecomposedTask,
    HierarchicalOffer,
    DetailedGeneratedSection,
    DetailedOfferPlan,
    PlannedSection,
    SectionCoverageAudit,
    SimpleGeneratedSection,
    OfferPlan,
    OfferEffortRow,
    OfferRevisionPatch,
    SimpleOfferPlan,
    SimpleEffortTable,
    TaskDecomposition,
    TaskEffortEstimation,
)


def _offer(**overrides):
    data = {
        "objet": "Integration LDAP",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Nous proposons la mise en oeuvre demandee."],
        "systemes_concernes": ["LDAP"],
        "sections": [{
            "section_id": "S1",
            "title": "Architecture technique",
            "paragraphs": ["La solution assurera l'integration LDAP demandee."],
            "covered_requirement_ids": ["R1"],
        }],
        "effort_rows": [
            {
                "nature": "Conception",
                "designation": "Conception de l'integration LDAP",
                "jours_homme": 5,
                "delai": "1 semaine",
            },
            {
                "nature": "Developpement",
                "designation": "Implementation de l'interface LDAP",
                "jours_homme": 10,
                "delai": "2 semaines",
            },
        ],
        "include_financial_section": True,
        "resolved_offer_type": "technical",
        "payment_conditions": [],
    }
    data.update(overrides)
    return HierarchicalOffer.model_validate(data)


def test_renderer_controls_table_headers_and_financial_total():
    rendered = render_offer(_offer(), daily_rate=FLAT_DAILY_RATE, currency="DT")
    table_lines = [line for line in rendered.splitlines() if line.startswith("|")]

    assert len(table_lines) == 5
    assert all(line.count("|") == 4 for line in table_lines)
    assert "Nature Prestation" not in rendered
    assert "Conception de l'integration LDAP" in rendered
    assert "Implementation de l'interface LDAP" in rendered
    assert "Montant total HT : 5 100,00 DT." in rendered
    assert "340" not in rendered
    assert "taux journalier" not in rendered.lower()


def test_renderer_uses_explicit_price_for_every_task_without_a_daily_rate():
    rendered = render_offer(
        _offer(financial_table=True, financial_row_price=1000),
        daily_rate=None,
        currency="DT",
    )

    assert rendered.count("2 000,00 DT |") == 1
    assert "Montant total HT : 2 000,00 DT." in rendered


@pytest.mark.parametrize(
    ("instruction", "expected"),
    [
        ("Chaque tache a un prix de 1 250,50 DT", 1250.5),
        ("Montant de 900 TND par chaque ligne", 900.0),
        ("Ajouter une colonne prix sans definir le montant", None),
    ],
)
def test_explicit_uniform_task_price_is_source_bound(instruction, expected):
    assert generate._explicit_uniform_task_price(instruction) == expected


def test_offer_plan_defaults_an_empty_salutation():
    plan = SimpleOfferPlan.model_validate({
        "objet": "Offre Gateway API",
        "salutation": "",
        "introduction": ["Notre proposition."],
        "sections": [{
            "section_id": "S1",
            "title": "Perimetre",
            "requirement_ids": ["R1"],
        }],
        "include_financial_section": False,
        "payment_conditions": [],
    })

    assert plan.salutation == "Monsieur le Directeur General,"


def test_renderer_uses_smaller_section_headers():
    rendered = render_offer(_offer(), daily_rate=None)
    headers = [line for line in rendered.splitlines() if line.startswith("#")]

    assert headers == [
        "### Architecture technique",
        "### Estimation des charges et delais",
    ]


def test_renderer_numbers_detailed_sections():
    rendered = render_offer(_offer(), detailed=True)

    assert "### 1 Architecture technique" in rendered


def test_detailed_renderer_preserves_hierarchy_bullets_and_footer_order():
    offer = _offer(sections=[
        {
            "section_id": "S1",
            "title": "Perimetre des travaux",
            "paragraphs": ["Le perimetre couvre les evolutions demandees."],
            "bullet_points": ["Creation de l'operation metier."],
            "level": 1,
            "covered_requirement_ids": ["R1"],
        },
        {
            "section_id": "S2",
            "title": "Gestion des demandes",
            "paragraphs": ["Le traitement est integre au service existant."],
            "bullet_points": ["Journalisation des requetes et reponses."],
            "level": 2,
            "covered_requirement_ids": ["R2"],
        },
        {
            "section_id": "S3",
            "title": "Etat de suivi",
            "paragraphs": ["Un suivi restitue le statut du traitement."],
            "bullet_points": ["Statuts en attente, accepte et rejete."],
            "level": 3,
            "covered_requirement_ids": ["R3"],
        },
    ])

    rendered = render_offer(offer, detailed=True)

    assert "### 1 Perimetre des travaux" in rendered
    assert "#### 1.1 Gestion des demandes" in rendered
    assert "##### 1.1.1 Etat de suivi" in rendered
    assert "- Journalisation des requetes et reponses." in rendered
    assert rendered.index("### Estimation des charges et delais") > rendered.index(
        "##### 1.1.1 Etat de suivi"
    )
    assert rendered.rstrip().endswith("[Poste]")


def test_simple_generated_sections_reject_detailed_only_bullets():
    with pytest.raises(ValidationError):
        SimpleGeneratedSection.model_validate({
            "section_id": "S1",
            "paragraphs": ["Perimetre concis."],
            "bullet_points": ["Detail qui ne doit pas etendre une offre simple."],
            "covered_requirement_ids": ["R1"],
        })


@pytest.mark.parametrize(
    "paragraph",
    [
        "Le plan inclut les dates clés et les里程碑，确保项目按时完成。",
        "The implementation plan defines all activities, resources, milestones, and delivery dates.",
    ],
)
def test_generated_sections_reject_non_french_prose(paragraph):
    with pytest.raises(ValidationError, match="only in French"):
        DetailedGeneratedSection.model_validate({
            "section_id": "S1",
            "paragraphs": [paragraph],
            "covered_requirement_ids": ["R1"],
        })


def test_generated_sections_accept_french_prose():
    section = DetailedGeneratedSection.model_validate({
        "section_id": "S1",
        "paragraphs": [
            "Le plan de mise en oeuvre précise les activités, les ressources et les dates de livraison."
        ],
        "covered_requirement_ids": ["R1"],
    })

    assert section.section_id == "S1"


def test_technical_french_label_is_not_misclassified_as_english():
    task = DecomposedTask.model_validate({
        "task_id": "T1",
        "nature": "Configuration",
        "designation": "Configuration de la Gateway API ou web-service",
        "resultat_attendu": "Gateway configurée pour les échanges sécurisés",
        "requirement_ids": ["R1"],
    })

    assert task.designation == "Configuration de la Gateway API ou web-service"


def test_model_supplied_delay_is_replaced_by_the_default_schedule():
    row = OfferEffortRow(
        nature="Integration",
        designation="Integration LDAP",
        jours_homme=2,
        delai="P2D",
    )

    assert row.delai == "15 jours calendaires"


@pytest.mark.parametrize("delay", ["", "   ", None])
def test_effort_row_derives_missing_delay_from_effort(delay):
    row = OfferEffortRow.model_validate({
        "nature": "Developpement",
        "designation": "Developpement du service",
        "jours_homme": 6.2,
        "delai": delay,
    })

    assert row.delai == "15 jours calendaires"


def test_effort_row_derives_delay_when_field_is_absent():
    row = OfferEffortRow.model_validate({
        "nature": "Tests",
        "designation": "Tests fonctionnels",
        "jours_homme": 1,
    })

    assert row.delai == "15 jours calendaires"


def test_effort_row_replaces_a_delay_shorter_than_the_effort():
    row = OfferEffortRow.model_validate({
        "nature": "Conception",
        "designation": "Conception de l'architecture MFA",
        "jours_homme": 3,
        "delai": "2 jours",
    })

    assert row.delai == "15 jours calendaires"


def test_effort_row_replaces_a_longer_model_delay_with_business_formula():
    row = OfferEffortRow.model_validate({
        "nature": "Integration",
        "designation": "Integration applicative",
        "jours_homme": 15,
        "delai": "4 semaines",
    })

    assert row.delai == "45 jours calendaires"


@pytest.mark.parametrize(
    "paragraph",
    [
        "Le taux journalier est applique.",
        "La prestation coute 15 000 EUR.",
        "Tarif propose : 10 000 € HT.",
        "Colonne A | Colonne B",
        "### Architecture technique",
    ],
)
def test_schema_rejects_rate_leaks_and_model_formatting(paragraph):
    with pytest.raises(ValidationError):
        _offer(sections=[{
            "section_id": "S1",
            "title": "Architecture technique",
            "paragraphs": [paragraph],
            "covered_requirement_ids": ["R1"],
        }])


def test_shipped_effort_reference_is_loaded():
    rows = load_effort_reference()

    assert len(rows) >= 55
    assert rows[0].categorie.casefold().startswith("op")
    assert rows[0].objet.casefold().endswith("crans")
    assert rows[0].duree_par_unite == 1.5


def test_fixed_packages_are_distinguished_from_per_unit_rows():
    rows = load_effort_reference()
    package = next(row for row in rows if row.objet == "Gateway API ou web-service complète")

    assert package.forfait_fixe is True
    assert package.duree_par_unite == 20
    assert rows[0].forfait_fixe is False
    reference = _format_effort_reference()
    assert "Gateway API ou web-service complète: 20.0 forfait fixe total" in reference
    assert "Opérations / Écrans: 1.5 jour(s) par unite" in reference


def test_selected_fixed_package_value_is_enforced():
    table = SimpleEffortTable.model_validate({"rows": [{
        "nature": "Integration",
        "designation": "Gateway API ou web-service complète",
        "jours_homme": 99,
        "delai": "4 semaines",
    }]})

    _enforce_fixed_package_values(table)

    assert table.rows[0].jours_homme == 20
    assert table.rows[0].delai == "45 jours calendaires"


def test_simple_effort_table_does_not_limit_work_to_three_rows():
    rows = [{
        "nature": "Tests",
        "designation": f"Activite technique {index}",
        "jours_homme": 1,
        "delai": "1 jour",
    } for index in range(1, 7)]

    assert len(SimpleEffortTable.model_validate({"rows": rows}).rows) == 6


def test_decomposition_rejects_an_administrative_requirement_as_a_task():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Proposition d'une solution MFA",
            "nature": "Conception",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Solution MFA proposee",
        }],
        "excluded_requirement_ids": [],
    })

    issues = _decomposition_issues(
        decomposition,
        [{"id": "R1", "text": "Proposition d'une solution MFA"}],
    )

    assert any("administrative" in issue for issue in issues)


def test_decomposition_accepts_a_concrete_atomic_requirement_as_a_task():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Interfaçage avec LDAP",
            "nature": "Integration",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Connexion LDAP opérationnelle",
        }],
        "excluded_requirement_ids": [],
    })

    assert _decomposition_issues(
        decomposition,
        [{"id": "R1", "text": "Interfaçage avec LDAP"}],
    ) == []


def test_normalization_excludes_offer_preparation_from_technical_tasks():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [
            {
                "task_id": "T1",
                "designation": "Préparation de l'offre technique",
                "nature": "Commercial",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Offre technique préparée",
            },
            {
                "task_id": "T2",
                "designation": "Interfaçage avec LDAP",
                "nature": "Integration",
                "requirement_ids": ["R2"],
                "resultat_attendu": "Connexion LDAP opérationnelle",
            },
        ],
        "excluded_requirement_ids": [],
    })

    normalized = _normalize_decomposition(
        decomposition,
        [
            {"id": "R1", "text": "Fournir une offre technique détaillée"},
            {"id": "R2", "text": "Interfaçage avec LDAP"},
        ],
    )

    assert [task.designation for task in normalized.tasks] == ["Interfaçage avec LDAP"]
    assert normalized.excluded_requirement_ids == ["R1"]


def test_normalization_adds_a_fallback_task_for_an_omitted_requirement():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Mise en place de la Gateway API",
            "nature": "Integration",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Gateway API opérationnelle",
        }],
        "excluded_requirement_ids": [],
    })
    requirements = [
        {"id": "R1", "text": "Mettre en place une Gateway API"},
        {"id": "R2", "text": "Sécuriser les échanges entre les systèmes"},
    ]

    normalized = _normalize_decomposition(decomposition, requirements)

    assert {item for task in normalized.tasks for item in task.requirement_ids} == {"R1", "R2"}
    assert _decomposition_issues(normalized, requirements) == []


def test_decomposition_preserves_a_flexible_internal_work_type():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "wrong",
            "designation": "Formation des utilisateurs a la solution MFA",
            "nature": "Assistance",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Utilisateurs formes",
        }],
        "excluded_requirement_ids": [],
    })

    normalized = _normalize_decomposition(
        decomposition,
        [{"id": "R1", "text": "Mettre en place la MFA"}],
    )

    assert normalized.tasks[0].task_id == "T1"
    assert normalized.tasks[0].nature == "Assistance"


def test_task_work_type_is_not_restricted_to_the_old_enum():
    task = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Revue des vulnerabilites du portail",
            "nature": "Audit de securite",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Vulnerabilites documentees",
        }],
        "excluded_requirement_ids": [],
    }).tasks[0]

    assert task.nature == "Audit de securite"


def test_redundant_administrative_task_is_removed_without_blocking_valid_work():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [
            {
                "task_id": "T1",
                "designation": "Developpement du portail de suivi",
                "nature": "Developpement",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Portail fonctionnel",
            },
            {
                "task_id": "T2",
                "designation": "Proposition technique du portail",
                "nature": "Conception",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Proposition preparee",
            },
        ],
        "excluded_requirement_ids": [],
    })

    normalized = _normalize_decomposition(
        decomposition,
        [{"id": "R1", "text": "Developper un portail de suivi"}],
    )

    assert [task.designation for task in normalized.tasks] == [
        "Developpement du portail de suivi"
    ]
    assert _decomposition_issues(
        normalized,
        [{"id": "R1", "text": "Developper un portail de suivi"}],
    ) == []


def test_flexible_administrative_work_type_is_removed_from_technical_tasks():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [
            {
                "task_id": "T1",
                "designation": "Configuration des politiques MFA",
                "nature": "Configuration",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Politiques configurees",
            },
            {
                "task_id": "T2",
                "designation": "Devis financier",
                "nature": "Administration",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Devis prepare",
            },
        ],
        "excluded_requirement_ids": [],
    })

    normalized = _normalize_decomposition(
        decomposition,
        [{"id": "R1", "text": "Mettre en place une solution MFA"}],
    )

    assert [task.designation for task in normalized.tasks] == [
        "Configuration des politiques MFA"
    ]


def test_custom_solution_development_requires_source_support():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [
            {
                "task_id": "T1",
                "designation": "Configuration des politiques MFA",
                "nature": "Configuration",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Politiques configurees",
            },
            {
                "task_id": "T2",
                "designation": "Developpement de la solution MFA",
                "nature": "Developpement sur mesure",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Solution developpee",
            },
        ],
        "excluded_requirement_ids": [],
    })
    requirements = [{"id": "R1", "text": "Mettre en place une solution MFA"}]

    implementation = _normalize_decomposition(
        decomposition,
        requirements,
        "La Banque souhaite mettre en place une solution MFA.",
    )
    custom_build = _normalize_decomposition(
        decomposition,
        requirements,
        "La Banque souhaite developper une solution MFA sur mesure.",
    )

    assert [task.task_id for task in implementation.tasks] == ["T1"]
    assert [task.task_id for task in custom_build.tasks] == ["T1", "T2"]


def test_high_level_solution_objective_can_use_one_concrete_implementation_task():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Implementation technique de la MFA",
            "nature": "Developpement",
            "requirement_ids": ["R1"],
            "resultat_attendu": "MFA disponible",
        }],
        "excluded_requirement_ids": [],
    })

    issues = _decomposition_issues(
        decomposition,
        [{"id": "R1", "text": "Mettre en place une solution MFA"}],
    )

    assert issues == []


def test_invalid_high_level_paraphrase_is_retried_with_concrete_tasks(monkeypatch):
    calls = []

    def fake_generate(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 1:
            tasks = [{
                "task_id": "T1",
                "designation": "Proposition d'une solution MFA",
                "nature": "Conception",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Solution proposee",
            }]
        else:
            tasks = [
                {
                    "task_id": "T1",
                    "designation": "Analyse des parcours d'authentification",
                    "nature": "Conception",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Parcours et contraintes identifies",
                },
                {
                    "task_id": "T2",
                    "designation": "Configuration des politiques MFA",
                    "nature": "Developpement",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Politiques MFA configurees",
                },
                {
                    "task_id": "T3",
                    "designation": "Integration aux applications concernees",
                    "nature": "Integration",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Flux d'authentification integres",
                },
                {
                    "task_id": "T4",
                    "designation": "Tests des parcours MFA",
                    "nature": "Tests",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Parcours verifies",
                },
            ]
        return TaskDecomposition(tasks=tasks, excluded_requirement_ids=[])

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    decomposition, issues = _decompose_tasks(
        [{"id": "R1", "text": "Mettre en place une solution MFA", "evidence": None}],
        ["applications internes"],
        "(no precedent available)",
    )

    assert len(calls) == 2
    assert issues == []
    assert len(decomposition.tasks) == 4
    assert all(not task.designation.startswith("Proposition") for task in decomposition.tasks)


def test_effort_rows_must_remain_linked_to_the_decomposed_tasks():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Configuration des politiques MFA",
            "nature": "Developpement",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Politiques configurees",
        }],
        "excluded_requirement_ids": [],
    })
    row = OfferEffortRow.model_validate({
        "nature": "Developpement",
        "designation": "Proposition d'une solution MFA",
        "jours_homme": 3,
        "delai": "3 jours",
        "task_ids": ["T1"],
    })

    issues = _effort_traceability_issues([row], decomposition)

    assert any("designation differente" in issue for issue in issues)


def test_task_traceability_covers_a_requirement_missing_from_concise_prose():
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Mise en oeuvre de la piste d'audit",
            "nature": "Developpement",
            "requirement_ids": ["R2"],
            "resultat_attendu": "Evenements traces",
        }],
        "excluded_requirement_ids": [],
    })
    audit = SectionCoverageAudit(
        covered_requirement_ids=["R1"],
        missing_requirement_ids=["R2"],
    )

    coverage = _summarize_coverage(
        [{"id": "R1"}, {"id": "R2"}],
        [audit],
        decomposition,
    )

    assert coverage["section_covered_ids"] == ["R1"]
    assert coverage["task_covered_ids"] == ["R2"]
    assert coverage["missing_ids"] == ["R2"]


def test_estimation_grounding_is_downgraded_without_a_real_reference(monkeypatch):
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Configuration des politiques MFA",
            "nature": "Developpement",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Politiques MFA configurees",
        }],
        "excluded_requirement_ids": [],
    })
    monkeypatch.setattr(generate, "load_effort_reference", lambda: [])
    monkeypatch.setattr(
        generate,
        "generer_modele_structure",
        lambda *args, **kwargs: TaskEffortEstimation.model_validate({
            "estimates": [{
                "task_id": "T1",
                "jours_homme": 4,
                "estimation_basis": "catalogue",
                "reference_designation": None,
            }],
        }),
    )
    rows, issues = _estimate_tasks(decomposition, "", "")

    assert issues == []
    assert rows[0].estimation_basis == "general_knowledge"


def test_plan_adds_a_section_for_omitted_requirements():
    plan = OfferPlan.model_validate({
        "objet": "Offre",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition."],
        "sections": [{
            "section_id": "model-id",
            "title": "Integration",
            "requirement_ids": ["R1", "UNKNOWN"],
        }],
        "include_financial_section": False,
        "payment_conditions": [],
    })
    requirements = [
        {"id": "R1", "text": "Integrer LDAP"},
        {"id": "R2", "text": "Realiser les tests"},
    ]

    normalized = _normalize_plan(plan, requirements)

    assert normalized.sections[0].requirement_ids == ["R1"]
    assert normalized.sections[1].title == "Exigences complementaires"
    assert normalized.sections[1].requirement_ids == ["R2"]


def test_simple_plan_consolidates_all_requirements_into_one_section():
    plan = SimpleOfferPlan.model_validate({
        "objet": "Offre",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition."],
        "sections": [{
            "section_id": "S1",
            "title": "Installation Gateway API",
            "requirement_ids": ["R1"],
        }],
        "include_financial_section": False,
        "payment_conditions": [],
    })
    requirements = [
        {"id": f"R{index}", "text": f"Exigence {index}"}
        for index in range(1, 4)
    ]

    normalized = _normalize_plan(plan, requirements)

    assert len(normalized.sections) == 1
    assert normalized.sections[0].title == "Perimetre de la prestation"
    assert normalized.sections[0].requirement_ids == ["R1", "R2", "R3"]


def test_requirements_are_deduplicated_after_normalization():
    requirements = _requirements_with_ids({
        "prestations_demandees": [
            "Installer la Gateway API",
            "  Installer la Gateway API. ",
            "Fournir une offre technique detaillee",
            "Fournir estimation des charges",
        ],
    })

    assert requirements == [{
        "id": "R1",
        "text": "Installer la Gateway API",
        "evidence": None,
        "source_ref": None,
    }]


def test_plan_merges_duplicate_normalized_titles():
    plan = OfferPlan.model_validate({
        "objet": "Offre",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition."],
        "sections": [
            {"section_id": "A", "title": "Integration API", "requirement_ids": ["R1"]},
            {"section_id": "B", "title": "Intégration API", "requirement_ids": ["R2"]},
        ],
        "include_financial_section": False,
        "payment_conditions": [],
    })

    normalized = _normalize_plan(plan, [
        {"id": "R1", "text": "Installer la Gateway"},
        {"id": "R2", "text": "Integrer Mobile Banking"},
    ])

    assert len(normalized.sections) == 1
    assert normalized.sections[0].requirement_ids == ["R1", "R2"]


def test_detailed_plan_keeps_omissions_within_twenty_five_sections():
    sections = [
        {
            "section_id": f"S{index}",
            "title": f"Section {index}",
            "requirement_ids": [f"R{index}"],
        }
        for index in range(1, 26)
    ]
    plan = DetailedOfferPlan.model_validate({
        "objet": "Offre",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition."],
        "sections": sections,
        "include_financial_section": False,
        "payment_conditions": [],
    })
    requirements = [
        {"id": f"R{index}", "text": f"Exigence {index}"}
        for index in range(1, 27)
    ]

    normalized = _normalize_plan(plan, requirements)

    assert len(normalized.sections) == 25
    assert normalized.sections[-1].requirement_ids == ["R25", "R26"]


def test_detailed_plan_uses_task_phases_when_one_high_level_requirement_exists():
    plan = DetailedOfferPlan.model_validate({
        "objet": "Offre MFA",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition."],
        "sections": [
            {"section_id": "A", "title": "Solution MFA", "requirement_ids": ["R1"]},
            {"section_id": "B", "title": "Solution MFA", "requirement_ids": ["R1"]},
        ],
        "include_financial_section": False,
        "payment_conditions": [],
    })
    decomposition = TaskDecomposition.model_validate({
        "tasks": [
            {
                "task_id": "T1",
                "designation": "Conception des parcours MFA",
                "nature": "Conception",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Parcours definis",
            },
            {
                "task_id": "T2",
                "designation": "Integration de la MFA",
                "nature": "Integration",
                "requirement_ids": ["R1"],
                "resultat_attendu": "MFA integree",
            },
            {
                "task_id": "T3",
                "designation": "Tests des parcours MFA",
                "nature": "Tests",
                "requirement_ids": ["R1"],
                "resultat_attendu": "Parcours verifies",
            },
        ],
        "excluded_requirement_ids": [],
    })

    normalized = _normalize_plan(
        plan,
        [{"id": "R1", "text": "Mettre en place une solution MFA"}],
        decomposition,
    )

    assert [section.title for section in normalized.sections] == [
        "Conception",
        "Integration et Tests",
    ]
    assert normalized.sections[0].task_ids == ["T1"]
    assert normalized.sections[1].task_ids == ["T2", "T3"]


def test_format_plans_enforce_useful_section_limits():
    base = {
        "objet": "Offre",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition."],
        "include_financial_section": False,
        "payment_conditions": [],
    }
    sections = [
        {"section_id": f"S{i}", "title": f"Section {i}", "requirement_ids": ["R1"]}
        for i in range(1, 4)
    ]

    with pytest.raises(ValidationError):
        SimpleOfferPlan.model_validate({**base, "sections": sections})

    assert len(DetailedOfferPlan.model_validate({**base, "sections": sections}).sections) == 3


def test_section_is_retried_once_after_independent_coverage_failure(monkeypatch):
    calls = []

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        calls.append((output_type, prompt, kwargs))
        if output_type is SimpleGeneratedSection:
            return SimpleGeneratedSection.model_validate({
                "section_id": "S1",
                "paragraphs": ["Integration LDAP."],
                "covered_requirement_ids": ["R1", "R2"],
            })
        audit_number = sum(call[0] is SectionCoverageAudit for call in calls)
        covered = ["R1"] if audit_number == 1 else ["R1", "R2"]
        return SectionCoverageAudit.model_validate({
            "covered_requirement_ids": covered,
            "missing_requirement_ids": [],
        })

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    section = PlannedSection(
        section_id="S1",
        title="Integration",
        requirement_ids=["R1", "R2"],
    )

    generated, audit = _generate_section(
        section,
        {"R1": "Integrer LDAP", "R2": "Executer les tests"},
        ["LDAP"],
        "simple",
    )

    generation_calls = [call for call in calls if call[0] is SimpleGeneratedSection]
    audit_calls = [call for call in calls if call[0] is SectionCoverageAudit]
    assert len(generation_calls) == 2
    assert len(audit_calls) == 2
    assert "Missing IDs: R2" in generation_calls[1][1]
    assert all(call[2]["num_ctx"] == 4096 for call in calls)
    assert generated.covered_requirement_ids == ["R1", "R2"]
    assert audit.missing_requirement_ids == []


def test_detailed_section_retries_when_an_internal_requirement_id_leaks(monkeypatch):
    generation_prompts = []

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is DetailedGeneratedSection:
            generation_prompts.append(prompt)
            paragraph = (
                "Pour repondre a la R2, nous mettons en place le suivi demande."
                if len(generation_prompts) == 1
                else "Nous mettons en place le suivi detaille de chaque demande."
            )
            return DetailedGeneratedSection.model_validate({
                "section_id": "S1",
                "paragraphs": [paragraph],
                "bullet_points": ["Le statut du traitement est restitue."],
                "covered_requirement_ids": ["R2"],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit.model_validate({
                "covered_requirement_ids": ["R2"],
                "missing_requirement_ids": [],
            })
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    generated, audit = _generate_section(
        PlannedSection(
            section_id="S1",
            title="Suivi des demandes",
            requirement_ids=["R2"],
        ),
        {"R2": "Mettre en place le suivi des demandes"},
        [],
        "cahier_des_charges",
    )

    assert len(generation_prompts) == 2
    assert "Remove these internal IDs" in generation_prompts[1]
    assert "R2" not in " ".join(generated.paragraphs + generated.bullet_points)
    assert audit.missing_requirement_ids == []


def test_detailed_section_retries_copied_demand_and_stock_opening(monkeypatch):
    source = (
        "Objet : Demande d'offre de service. Monsieur, nous vous sollicitons "
        "pour developper un portail de suivi des demandes clients permettant "
        "la consultation de l'etat des dossiers et la reception de notifications."
    )
    generation_prompts = []

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is DetailedGeneratedSection:
            generation_prompts.append(prompt)
            paragraphs = [
                source,
                "Pour repondre a vos besoins, nous proposons le suivi des dossiers.",
                "Le portail restitue directement l'etat de chaque dossier.",
            ]
            return DetailedGeneratedSection.model_validate({
                "section_id": "S1",
                "paragraphs": [paragraphs[len(generation_prompts) - 1]],
                "bullet_points": [],
                "covered_requirement_ids": ["R1"],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit(
                covered_requirement_ids=["R1"],
                missing_requirement_ids=[],
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    generated, _ = _generate_section(
        PlannedSection(
            section_id="S1",
            title="Suivi des dossiers",
            requirement_ids=["R1"],
        ),
        {"R1": "Consulter l'etat des dossiers"},
        [],
        "cahier_des_charges",
        source_text=source,
    )

    assert len(generation_prompts) == 3
    assert "Do not reproduce the demand letter" in generation_prompts[1]
    assert "Replace generic openings" in generation_prompts[2]
    assert generated.paragraphs == [
        "Le portail restitue directement l'etat de chaque dossier."
    ]


def test_persistent_demand_copy_uses_task_grounded_fallback(monkeypatch):
    source = (
        "Objet : Demande d'offre de service. Nous vous sollicitons afin de "
        "developper un portail permettant de consulter les dossiers clients "
        "et de recevoir toutes les notifications associees a leur traitement."
    )

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is DetailedGeneratedSection:
            return DetailedGeneratedSection.model_validate({
                "section_id": "S1",
                "paragraphs": [source],
                "bullet_points": [],
                "covered_requirement_ids": ["R1"],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit(
                covered_requirement_ids=["R1"],
                missing_requirement_ids=[],
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    decomposition = TaskDecomposition.model_validate({
        "tasks": [{
            "task_id": "T1",
            "designation": "Developpement de la consultation des dossiers",
            "nature": "Developpement",
            "requirement_ids": ["R1"],
            "resultat_attendu": "Etat des dossiers consultable",
        }],
        "excluded_requirement_ids": [],
    })

    generated, _ = _generate_section(
        PlannedSection(
            section_id="S1",
            title="Suivi des dossiers",
            requirement_ids=["R1"],
            task_ids=["T1"],
        ),
        {"R1": "Consulter l'etat des dossiers"},
        [],
        "cahier_des_charges",
        decomposed_tasks=decomposition.tasks,
        source_text=source,
    )

    assert generated.paragraphs == [
        "Les travaux couvrent Developpement de la consultation des dossiers."
    ]
    assert "Demande d'offre" not in generated.paragraphs[0]


def test_introduction_drops_copied_demand_letter():
    source = (
        "Objet : Demande d'offre de service. Nous vous sollicitons pour "
        "developper un portail de suivi des demandes clients."
    )

    assert _clean_introduction([source], "Offre de portail", source) == [
        "Cette offre presente notre proposition pour portail."
    ]


def test_introduction_drops_demand_side_paraphrase():
    introduction = (
        "La Banque recherche un partenaire pour developper et deployer un "
        "portail de suivi des demandes clients."
    )

    assert _clean_introduction(
        [introduction],
        "Offre de portail de suivi des demandes clients",
    ) == [
        "Cette offre presente notre proposition pour portail de suivi des demandes clients."
    ]


def test_requirements_keep_only_their_short_exact_source_excerpt():
    source = "Introduction generale.\nIntegrer LDAP au portail existant.\nConclusion."

    requirements = _requirements_with_ids(
        {"prestations_demandees": ["Integrer LDAP"]},
        source,
    )

    assert requirements[0]["evidence"] == "Integrer LDAP au portail existant."
    assert "Introduction generale" not in requirements[0]["evidence"]


def test_requirements_exclude_offer_instructions_and_duplicate_system_labels():
    requirements = _requirements_with_ids({
        "systemes_concernes": ["Solution Mobile Banking"],
        "prestations_demandees": [
            "Mettre en place une Gateway API",
            "Offre financiere pour cette realisation",
            "Offre technique tres detaillee",
            "Solution Mobile Banking",
        ],
    })

    assert [item["text"] for item in requirements] == [
        "Mettre en place une Gateway API"
    ]


def test_requirements_exclude_bare_process_context():
    requirements = _requirements_with_ids({
        "prestations_demandees": [
            "Mettre en place une Gateway API",
            "Processus digitalises",
        ],
    })

    assert [item["text"] for item in requirements] == [
        "Mettre en place une Gateway API"
    ]


def test_engineer_revision_can_expand_a_simple_offer(monkeypatch):
    current = {
        "objet": "Offre API",
        "salutation": "Madame, Monsieur,",
        "introduction": ["Notre proposition."],
        "systemes_concernes": ["UniB@nk"],
        "sections": [{
            "section_id": "S1",
            "title": "Perimetre de la prestation",
            "paragraphs": ["Integration demandee."],
            "covered_requirement_ids": ["R1", "R2"],
        }],
        "effort_rows": [{
            "nature": "Integration",
            "designation": "Gateway API ou web-service complète",
            "jours_homme": 99,
            "delai": "4 semaines",
        }],
        "include_financial_section": False,
        "payment_conditions": [],
    }

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "section_operations": [{
                    "operation": "add",
                    "after_section_id": "S1",
                    "section": {
                        "section_id": "new-2",
                        "title": "Tests",
                        "paragraphs": ["Tests techniques."],
                        "covered_requirement_ids": ["R2"],
                    },
                }],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit.model_validate({
                "covered_requirement_ids": ["R1", "R2"],
                "missing_requirement_ids": [],
            })
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    structure, rendered, coverage = generate.revise_offer(
        current,
        "Ajouter les tests.",
        {
            "format_offre": "simple",
            "systemes_concernes": ["UniB@nk"],
            "prestations_demandees": ["Integrer UniB@nk", "Realiser les tests"],
        },
    )

    assert [section["title"] for section in structure["sections"]] == [
        "Perimetre de la prestation", "Tests"
    ]
    assert structure["effort_rows"][0]["jours_homme"] == 99
    assert coverage["missing_ids"] == []
    assert coverage["engineer_authorized_revision"] is True
    assert "### Perimetre de la prestation" in rendered
    assert "### Tests" in rendered


def test_effort_revision_detaches_stale_generated_traceability(monkeypatch):
    current = _offer(
        task_decomposition={
            "tasks": [
                {
                    "task_id": "T1",
                    "designation": "Developpement du portail",
                    "nature": "Developpement",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Portail developpe",
                },
                {
                    "task_id": "T2",
                    "designation": "Gestion des notifications",
                    "nature": "Developpement",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Notifications gerees",
                },
            ],
            "excluded_requirement_ids": [],
        },
        effort_rows=[{
            "nature": "Developpement",
            "designation": "Developpement du portail",
            "task_ids": ["T1", "T2"],
            "jours_homme": 16,
            "delai": "16 jours",
        }],
    ).model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "effort_row_operations": [
                    {
                        "operation": "update",
                        "target_designation": "Developpement du portail",
                        "changes": {
                            "task_ids": [],
                            "jours_homme": 10,
                        },
                    },
                    {
                        "operation": "add",
                        "row": {
                        "nature": "Developpement",
                        "designation": "Gestion des notifications",
                        "jours_homme": 6,
                        },
                    },
                ],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit(
                covered_requirement_ids=["R1"],
                missing_requirement_ids=[],
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    structure, rendered, coverage = generate.revise_offer(
        current,
        "Remplace librement les lignes du tableau.",
        {
            "format_offre": "simple",
            "systemes_concernes": ["LDAP"],
            "prestations_demandees": ["Developper le portail"],
        },
    )

    assert len(structure["effort_rows"]) == 2
    assert structure["task_decomposition"] == current["task_decomposition"]
    assert coverage["engineer_authorized_revision"] is True
    assert coverage["decomposition_issues"]
    assert validate_draft(
        rendered,
        {"format_offre": "simple", "systemes_concernes": ["LDAP"]},
        structure,
        coverage,
    )["blocking_warnings"] == []


def test_financial_table_revision_cannot_rewrite_unrelated_content(monkeypatch):
    current = _offer(
        include_financial_section=False,
        payment_conditions=[],
    ).model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "systemes_concernes": [],
                "section_operations": [{
                    "operation": "add",
                    "section": {
                        "section_id": "wrong",
                        "title": "Conditions commerciales",
                        "paragraphs": ["Contenu sans rapport avec la demande."],
                        "covered_requirement_ids": [],
                    },
                }],
                "effort_row_operations": [
                    {
                        "operation": "update",
                        "target_designation": "Conception de l'integration LDAP",
                        "changes": {
                            "designation": "Cadrage des taches",
                            "jours_homme": 2,
                        },
                    },
                    {
                        "operation": "update",
                        "target_designation": "Implementation de l'interface LDAP",
                        "changes": {
                            "designation": "Realisation des taches",
                            "jours_homme": 3,
                        },
                    },
                ],
                "payment_conditions": ["50 % a la commande."],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit(
                covered_requirement_ids=["R1"],
                missing_requirement_ids=[],
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    demande = {
        "format_offre": "simple",
        "systemes_concernes": ["LDAP"],
        "prestations_demandees": ["Integrer LDAP"],
    }
    structure, rendered, coverage = generate.revise_offer(
        current,
        (
            "Cree un tableau dans l'offre financier, dans lequel les taches "
            "de l'estimation des delais ont chacune un prix de 1000 DT."
        ),
        demande,
    )

    assert structure["systemes_concernes"] == current["systemes_concernes"]
    assert structure["sections"] == current["sections"]
    assert structure["payment_conditions"] == current["payment_conditions"]
    assert structure["include_financial_section"] is True
    assert structure["financial_table"] is True
    assert "| Tache | Charge | Prix HT |" in rendered
    assert "| Charge globale de realisation | 15 J/H | 2 000,00 DT |" in rendered
    assert "Montant total HT : 2 000,00 DT." in rendered
    assert "50 % a la commande" not in rendered
    assert "LDAP" in rendered
    assert coverage["missing_ids"] == []
    assert validate_draft(rendered, demande, structure, coverage)["blocking_warnings"] == []


def test_financial_revision_is_applied_when_model_returns_empty_patch(monkeypatch):
    current = _offer(include_financial_section=False).model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        raise AssertionError("A simple financial revision must be deterministic")

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    structure, rendered, coverage = generate.revise_offer(
        current,
        "ajoute une offre financiere",
        {
            "format_offre": "simple",
            "systemes_concernes": ["LDAP"],
            "prestations_demandees": ["Integrer LDAP"],
        },
    )

    assert structure["include_financial_section"] is True
    assert "### Offre financiere" in rendered
    assert "Montant total HT" in rendered
    assert coverage["revision_changed_fields"] == ["include_financial_section"]


def test_repeated_financial_revision_adds_detail_instead_of_becoming_noop(monkeypatch):
    current = _offer(
        include_financial_section=True,
        financial_table=False,
    ).model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        raise AssertionError("A simple financial revision must be deterministic")

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    structure, rendered, coverage = generate.revise_offer(
        current,
        "ajoute une offre financiere",
        {
            "format_offre": "simple",
            "systemes_concernes": ["LDAP"],
            "prestations_demandees": ["Integrer LDAP"],
        },
    )

    assert structure["financial_table"] is True
    assert "| Tache | Charge | Prix HT |" in rendered
    assert coverage["revision_changed_fields"] == [
        "financial_table",
        "include_financial_section",
    ]


def test_delivery_deadline_revision_cannot_create_payment_conditions(monkeypatch):
    current = _offer(payment_conditions=[]).model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "payment_conditions": ["50 % a la commande."],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit(
                covered_requirement_ids=["R1"],
                missing_requirement_ids=[],
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    with pytest.raises(RevisionApplicationError, match="aucun changement effectif"):
        generate.revise_offer(
            current,
            "Ramener l'echeance de realisation a trois mois.",
            {
                "format_offre": "simple",
                "systemes_concernes": ["LDAP"],
                "prestations_demandees": ["Integrer LDAP"],
            },
        )


def test_testing_phase_revision_adds_impacts_without_replacing_existing_content(monkeypatch):
    current = _offer(
        sections=[
            {
                "section_id": "S1",
                "title": "Architecture",
                "paragraphs": ["Architecture LDAP."],
                "covered_requirement_ids": ["R1"],
            },
            {
                "section_id": "S2",
                "title": "Implementation",
                "paragraphs": ["Implementation LDAP."],
                "covered_requirement_ids": ["R1"],
            },
        ],
    ).model_dump()

    audit_calls = 0

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        nonlocal audit_calls
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "section_operations": [{
                    "operation": "add",
                    "section_id": "S3",
                    "after_section_id": "S2",
                    "section": {
                        "section_id": "S3",
                        "title": "Tests et validation",
                        "paragraphs": ["Des tests fonctionnels valideront la realisation."],
                    },
                }],
                "effort_row_operations": [{
                    "operation": "add",
                    "after_designation": "Implementation de l'interface LDAP",
                    "row": {
                        "nature": "Tests",
                        "designation": "Tests fonctionnels et validation LDAP",
                        "jours_homme": 3,
                    },
                }],
            })
        if output_type is SectionCoverageAudit:
            audit_calls += 1
            return SectionCoverageAudit(
                covered_requirement_ids=["R1"],
                missing_requirement_ids=[],
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)
    structure, rendered, coverage = generate.revise_offer(
        current,
        "ajout une phase de test",
        {
            "format_offre": "cahier_des_charges",
            "systemes_concernes": ["LDAP"],
            "prestations_demandees": ["Integrer LDAP"],
        },
    )

    assert structure["introduction"] == current["introduction"]
    assert structure["sections"][:2] == current["sections"]
    assert [section["title"] for section in structure["sections"]] == [
        "Architecture", "Implementation", "Tests et validation"
    ]
    assert structure["effort_rows"][:2] == current["effort_rows"]
    assert structure["effort_rows"][2]["jours_homme"] == 3
    assert "Montant total HT : 6 120,00 DT." in rendered
    assert coverage["revision_changed_fields"] == ["effort_rows", "sections"]
    assert audit_calls == 0


def test_added_section_gets_safe_id_when_model_reuses_existing_id(monkeypatch):
    current = _offer().model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "section_operations": [{
                    "operation": "add",
                    "section_id": "S1",
                    "section": {
                        "section_id": "S1",
                        "title": "Tests",
                        "paragraphs": ["Tests fonctionnels."],
                    },
                }],
            })
        if output_type is SectionCoverageAudit:
            raise AssertionError("Unchanged sections must not be re-audited")
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    structure, _, _ = generate.revise_offer(
        current,
        "Ajouter une phase de test",
        {"format_offre": "simple", "prestations_demandees": ["Integrer LDAP"]},
    )

    assert [section["section_id"] for section in structure["sections"]] == [
        "S1", "REV-1"
    ]


def test_signature_revision_changes_bottom_fields_not_recipient_salutation(monkeypatch):
    current = _offer().model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch.model_validate({
                "salutation": "Monsieur Lassad Directeur MPSoft,",
                "signatory_name": "Lassad",
                "signatory_title": "Directeur MPSoft",
            })
        if output_type is SectionCoverageAudit:
            raise AssertionError("Unchanged sections must not be re-audited")
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    structure, rendered, coverage = generate.revise_offer(
        current,
        "change the [nom] and [poste] at the bottom of the page to lassad directeur mpsoft",
        {"format_offre": "simple", "prestations_demandees": ["Integrer LDAP"]},
    )

    assert structure["salutation"] == current["salutation"]
    assert structure["signatory_name"] == "Lassad"
    assert structure["signatory_title"] == "Directeur MPSoft"
    assert rendered.rstrip().endswith("Lassad\nDirecteur MPSoft")
    assert "Monsieur Lassad Directeur MPSoft" not in rendered
    assert coverage["revision_changed_fields"] == ["signatory_name", "signatory_title"]


def test_signature_instruction_rejects_salutation_only_model_response(monkeypatch):
    current = _offer().model_dump()

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is OfferRevisionPatch:
            return OfferRevisionPatch(
                salutation="Monsieur Lassad Directeur MPSoft,"
            )
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    with pytest.raises(RevisionApplicationError, match="aucun changement effectif"):
        generate.revise_offer(
            current,
            "change the [nom] and [poste] at the bottom of the page to lassad directeur mpsoft",
            {"format_offre": "simple", "prestations_demandees": ["Integrer LDAP"]},
        )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Demande d'offre de service", "Proposition commerciale"),
        ("Demande d'offre de service : migration Oracle", "Offre de migration Oracle"),
        ("Objet : intégration LDAP", "Offre de intégration LDAP"),
        ("Offre de maintenance", "Offre de maintenance"),
    ],
)
def test_offer_object_always_uses_offer_wording(source: str, expected: str) -> None:
    assert _normalize_offer_object(source) == expected
