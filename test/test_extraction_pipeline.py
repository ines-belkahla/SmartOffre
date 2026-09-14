from ai import generate, llm_client
from ai.extract import CHUNK_SIZE, _chunk_text, _merge_raw, appliquer_audit
from ai.offer_structure import (
    DetailedGeneratedSection,
    DetailedOfferPlan,
    TaskDecomposition,
    TaskEffortEstimation,
    SectionCoverageAudit,
    SimpleGeneratedSection,
    SimpleOfferPlan,
)
from ai.generation_prompts import SECTION_SYSTEM_PROMPT


def test_chunking_prefers_boundaries_and_respects_size():
    text = ("premier paragraphe\n" * 150) + ("second paragraphe\n" * 150)

    chunks = _chunk_text(text)

    assert len(chunks) > 1
    assert all(len(chunk) <= CHUNK_SIZE for chunk in chunks)
    assert all(chunk.endswith("\n") for chunk in chunks[:-1])


def test_merge_preserves_requirement_order_and_handles_unhashable_values():
    destination = {
        "prestations_demandees": ["Premiere exigence", {"texte": "inattendu"}],
        "systemes_concernes": ["UniB@nk"],
    }
    source = {
        "prestations_demandees": ["Deuxieme exigence", "Premiere exigence"],
        "systemes_concernes": ["Mobile Payment", "UniB@nk"],
    }

    _merge_raw(destination, source)

    assert destination["prestations_demandees"] == [
        "Premiere exigence",
        {"texte": "inattendu"},
        "Deuxieme exigence",
    ]
    assert destination["systemes_concernes"] == ["UniB@nk", "Mobile Payment"]


def test_merge_preserves_validity_across_long_demande_chunks():
    destination = {"valide": False, "raison": "En-tete sans besoin"}

    _merge_raw(destination, {"valide": True, "raison": None})

    assert destination["valide"] is True
    assert destination["raison"] is None


def test_extraction_prompt_requires_complete_requirements(monkeypatch):
    captured = {}

    def fake_chat(**kwargs):
        captured.update(kwargs)
        return {"message": {"content": "{}"}}

    monkeypatch.setattr(llm_client.ollama, "chat", fake_chat)
    llm_client.extraire_json("source", {"type": "object"}, "demande", [])

    prompt = captured["messages"][0]["content"]
    assert "EVERY explicit requested task" in prompt
    assert "Fournir une offre financiere" in prompt
    assert "Mobile Payment" in prompt
    assert "LDAP" in prompt


def test_primary_extraction_retries_once_after_truncated_json(monkeypatch):
    calls = []

    def fake_chat(**kwargs):
        calls.append(kwargs["options"]["num_predict"])
        content = '{"client": "BTS"' if len(calls) == 1 else '{"client": "BTS"}'
        return {"message": {"content": content}}

    monkeypatch.setattr(llm_client.ollama, "chat", fake_chat)

    result = llm_client.extraire_json(
        "demande", {"type": "object"}, "demande", []
    )

    assert result == {"client": "BTS"}
    assert calls == [1200, 2400]


def test_structured_generation_retry_includes_validation_error(monkeypatch):
    calls = []

    def fake_chat(**kwargs):
        calls.append(kwargs)
        paragraph = "### Analyse" if len(calls) == 1 else "Analyse de la demande."
        return {
            "message": {
                "content": (
                    '{"section_id":"S1","paragraphs":["'
                    + paragraph
                    + '"],"covered_requirement_ids":["R1"],"bullet_points":[]}'
                )
            }
        }

    monkeypatch.setattr(llm_client.ollama, "chat", fake_chat)

    result = llm_client.generer_modele_structure(
        "Generate section S1.",
        SECTION_SYSTEM_PROMPT,
        DetailedGeneratedSection,
    )

    assert result.paragraphs == ["Analyse de la demande."]
    assert "VALIDATION ERROR" not in calls[0]["messages"][1]["content"]
    assert "VALIDATION ERROR" in calls[1]["messages"][1]["content"]
    assert "presentation syntax" in calls[1]["messages"][1]["content"]


def test_section_prompt_explicitly_forbids_markdown_headings():
    assert "no headings or # prefixes" in SECTION_SYSTEM_PROMPT


def test_audit_appends_only_missing_source_backed_fields():
    extraction = {
        "client": "BTS",
        "systemes_concernes": ["UniB@nk"],
        "prestations_demandees": ["Migrer le code"],
        "contenu": "Migration Oracle.",
    }
    audit = {
        "client": "Wrong replacement",
        "date": "28 dec 2020",
        "systemes_manquants": ["LDAP", "UniB@nk"],
        "exigences_manquantes": ["Fournir les delais"],
        "contenu_manquant": "Tests de performance requis.",
    }

    appliquer_audit(extraction, audit)

    assert extraction["client"] == "BTS"
    assert extraction["date"] == "28 dec 2020"
    assert extraction["systemes_concernes"] == ["UniB@nk", "LDAP"]
    assert extraction["prestations_demandees"] == ["Migrer le code", "Fournir les delais"]
    assert extraction["contenu"].endswith("Tests de performance requis.")


def test_audit_promotes_named_applications_from_requirements():
    extraction = {
        "systemes_concernes": ["UniB@nk"],
        "prestations_demandees": [
            "Integrer de nouveaux services a l'application Mobile Payment",
            "Realiser un interfacage avec LDAP",
        ],
    }

    appliquer_audit(
        extraction,
        {"systemes_manquants": [], "exigences_manquantes": []},
    )

    assert extraction["systemes_concernes"] == ["UniB@nk", "Mobile Payment", "LDAP"]


def test_audit_preserves_explicit_annex_and_offer_requests_from_source():
    extraction = {"systemes_concernes": [], "prestations_demandees": []}
    source = """1- La liste des Prerequis Techniques
2- Un Planning de Realisation
Nous demandons une offre financiere et une offre technique detaillee.
Les delais de realisation doivent etre fournis.
Interfacage avec LDAP et application Mobile Payment.
"""

    appliquer_audit(
        extraction,
        {"systemes_manquants": [], "exigences_manquantes": []},
        source,
    )

    combined = " ".join(extraction["prestations_demandees"]).lower()
    assert "prerequis techniques" in combined
    assert "planning de realisation" in combined
    assert "offre financiere" in combined
    assert "offre technique" in combined
    assert "delais de realisation" in combined
    assert "LDAP" in extraction["systemes_concernes"]
    assert "Mobile Payment" in extraction["systemes_concernes"]


def test_generation_receives_extracted_systems_and_requirements(monkeypatch):
    structured = {
        "valide": True,
        "categorie": "demande_service",
        "client": "BTS",
        "objet": "Gateway API",
        "systemes_concernes": ["UniB@nk", "Mobile Payment"],
        "prestations_demandees": ["Integrer les services", "Fournir les delais"],
        "contenu": "Modernisation",
    }
    captured = {}
    monkeypatch.setattr(
        generate, "extraire_demande_structuree", lambda *args, **kwargs: dict(structured)
    )
    monkeypatch.setattr(generate, "find_precedents", lambda *args, **kwargs: [])
    monkeypatch.setattr(generate, "_format_effort_reference", lambda: "")
    monkeypatch.setattr(generate, "_log", lambda entry: None)

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        if output_type is TaskDecomposition:
            captured["decomposition_prompt"] = prompt
            return TaskDecomposition.model_validate({
                "tasks": [{
                    "task_id": "model-task",
                    "designation": "Developpement des interfaces d'integration",
                    "nature": "Integration",
                    "requirement_ids": ["R1"],
                    "resultat_attendu": "Interfaces operationnelles entre les services",
                }],
                "excluded_requirement_ids": [],
            })
        if output_type is SimpleOfferPlan:
            captured["prompt"] = prompt
            captured["plan_system_prompt"] = system_prompt
            return SimpleOfferPlan.model_validate({
                "objet": "Offre Gateway API",
                "salutation": "Monsieur le Directeur General,",
                "introduction": ["Nous proposons l'integration demandee."],
                "sections": [{
                    "section_id": "S1",
                    "title": "Perimetre fonctionnel",
                    "requirement_ids": ["R1"],
                }],
                "include_financial_section": False,
                "payment_conditions": [],
            })
        if output_type is SimpleGeneratedSection:
            captured["section_system_prompt"] = system_prompt
            return SimpleGeneratedSection.model_validate({
                "section_id": "S1",
                "paragraphs": ["Integration des services demandes."],
                "covered_requirement_ids": ["R1"],
            })
        if output_type is SectionCoverageAudit:
            return SectionCoverageAudit.model_validate({
                "covered_requirement_ids": ["R1"],
                "missing_requirement_ids": [],
            })
        if output_type is TaskEffortEstimation:
            return TaskEffortEstimation.model_validate({"estimates": [{
                "task_id": "T1",
                "jours_homme": 10,
                "estimation_basis": "general_knowledge",
                "reference_designation": None,
            }]})
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    result = generate.generate_offer_from_demande(
        "demande",
        [],
    )

    assert "Systems: UniB@nk, Mobile Payment" in captured["prompt"]
    assert "- R1: Integrer les services" in captured["prompt"]
    assert "Fournir les delais" not in captured["decomposition_prompt"]
    assert result["format_offre"] == "simple"
    assert "SELECTED FORMAT: OFFRE SIMPLE" in captured["plan_system_prompt"]
    assert "SELECTED FORMAT: OFFRE SIMPLE" in captured["section_system_prompt"]
    assert "| Designation | Nombre de jours/Homme |" in result["draft_text"]
    assert result["offer_structure"]["effort_rows"][0]["jours_homme"] == 10
    assert result["offer_structure"]["effort_rows"][0]["delai"] == "15 jours calendaires"
    assert result["offer_structure"]["effort_rows"][0]["task_ids"] == ["T1"]
    assert result["requirement_coverage"]["missing_ids"] == []


def test_detailed_generation_builds_hierarchy_without_changing_footer(monkeypatch):
    structured = {
        "valide": True,
        "categorie": "demande_service",
        "client": "BTS",
        "objet": "Evolution du portail marchand",
        "systemes_concernes": ["UniB@nk"],
        "prestations_demandees": [
            "Creer une operation de gestion des demandes",
            "Afficher le statut detaille du traitement",
            "Journaliser les echanges HTTPS",
        ],
        "contenu": "Evolution fonctionnelle et technique detaillee.",
    }
    monkeypatch.setattr(
        generate, "extraire_demande_structuree", lambda *args, **kwargs: dict(structured)
    )
    monkeypatch.setattr(generate, "find_precedents", lambda *args, **kwargs: [])
    monkeypatch.setattr(generate, "_format_effort_reference", lambda: "")
    monkeypatch.setattr(generate, "_log", lambda entry: None)
    section_number = 0

    def fake_generate(prompt, system_prompt, output_type, **kwargs):
        nonlocal section_number
        if output_type is TaskDecomposition:
            return TaskDecomposition.model_validate({
                "tasks": [
                    {
                        "task_id": f"source-{index}",
                        "designation": designation,
                        "nature": nature,
                        "requirement_ids": [f"R{index}"],
                        "resultat_attendu": result,
                    }
                    for index, (designation, nature, result) in enumerate([
                        ("Developpement de l'operation de gestion", "Developpement", "Operation disponible"),
                        ("Developpement de l'etat de suivi", "Developpement", "Statut consultable"),
                        ("Integration de la journalisation HTTPS", "Integration", "Echanges traces"),
                    ], start=1)
                ],
                "excluded_requirement_ids": [],
            })
        if output_type is DetailedOfferPlan:
            return DetailedOfferPlan.model_validate({
                "objet": "Offre Evolution du portail marchand",
                "salutation": "Monsieur le Directeur General,",
                "introduction": ["Notre proposition couvre les evolutions demandees."],
                "sections": [
                    {"section_id": "A", "title": "Perimetre des travaux", "requirement_ids": ["R1"], "task_ids": ["T1"], "level": 1},
                    {"section_id": "B", "title": "Gestion des demandes", "requirement_ids": ["R2"], "task_ids": ["T2"], "level": 2},
                    {"section_id": "C", "title": "Tracabilite des echanges", "requirement_ids": ["R3"], "task_ids": ["T3"], "level": 3},
                ],
                "include_financial_section": False,
                "payment_conditions": [],
            })
        if output_type is DetailedGeneratedSection:
            section_number += 1
            return DetailedGeneratedSection.model_validate({
                "section_id": f"S{section_number}",
                "paragraphs": [f"La prestation couvre le volet fonctionnel {section_number}."],
                "bullet_points": [f"Detail source du volet {section_number}."],
                "covered_requirement_ids": [f"R{section_number}"],
            })
        if output_type is SectionCoverageAudit:
            requirement_id = next(
                value for value in ("R1", "R2", "R3") if f"- {value}:" in prompt
            )
            return SectionCoverageAudit.model_validate({
                "covered_requirement_ids": [requirement_id],
                "missing_requirement_ids": [],
            })
        if output_type is TaskEffortEstimation:
            return TaskEffortEstimation.model_validate({
                "estimates": [
                    {
                        "task_id": f"T{index}",
                        "jours_homme": 3,
                        "estimation_basis": "general_knowledge",
                        "reference_designation": None,
                    }
                    for index in range(1, 4)
                ]
            })
        raise AssertionError(output_type)

    monkeypatch.setattr(generate, "generer_modele_structure", fake_generate)

    result = generate.generate_offer_from_demande(
        "demande detaillee",
        [],
        format_offre="cahier_des_charges",
    )

    assert result["status"] == "draft_generated"
    assert "### 1 Perimetre des travaux" in result["draft_text"]
    assert "#### 1.1 Gestion des demandes" in result["draft_text"]
    assert "##### 1.1.1 Tracabilite des echanges" in result["draft_text"]
    assert "- Detail source du volet 3." in result["draft_text"]
    assert result["draft_text"].index("### Estimation des charges et delais") > result["draft_text"].index("##### 1.1.1")
    assert all(f"R{index}" not in result["draft_text"] for index in range(1, 4))
    assert [section["level"] for section in result["offer_structure"]["sections"]] == [1, 2, 3]


def test_generic_application_groups_are_scopes_not_named_systems():
    extraction = {
        "systemes_concernes": [
            "applications internes",
            "plateformes digitales",
            "solution_de_gestion_electronique_des_documents",
            "portail_de_suivi_des_demandes_clients",
            "LDAP",
        ],
        "prestations_demandees": ["Integrer une solution MFA"],
    }

    appliquer_audit(extraction, {"systemes_manquants": [], "exigences_manquantes": []})

    assert extraction["systemes_concernes"] == ["LDAP"]
    assert extraction["perimetres_concernes"] == [
        "applications internes", "plateformes digitales"
    ]
    assert extraction["solutions_cibles"] == [
        "solution_de_gestion_electronique_des_documents",
        "portail_de_suivi_des_demandes_clients",
    ]
