import pytest

from ai.quality import demand_has_explicit_payment_terms, validate_draft


def test_valid_draft_passes_available_checks():
    demande = {"systemes_concernes": ["UniB@nk"], "contenu": "Mise en place API"}
    draft = """Objet : Offre API
Monsieur le Directeur,
| Nature Prestation | Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|---|
| Developpement | Integration UniB@nk | 10 J/H | 2 semaines |
Veuillez agreer, Monsieur le Directeur, nos salutations respectueuses.
"""

    result = validate_draft(draft, demande)

    assert result["passed"] is True
    assert result["systems_preserved"] == 1
    assert result["arithmetic_checked"] is False


def test_draft_flags_wrong_arithmetic_and_unsupported_content():
    demande = {"systemes_concernes": ["UniB@nk"], "contenu": "Migration API"}
    draft = """Objet : Offre API
| Nature Prestation | Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|---|
| Developpement | UniB@nk, voir Annexe | 40 J/H | 2 mois |
Offre financiere : 40 J/H x 337.5 DT/jour = 12,000.00 DT.
Le taux journalier est de 337.5 DT/jour.
Conditions de paiement : 50% a la signature.
Veuillez agreer, Monsieur, nos salutations.
"""

    result = validate_draft(draft, demande)

    assert result["arithmetic_checked"] is True
    assert result["arithmetic_passed"] is False
    assert len(result["risk_flags"]) == 4
    assert any("hors de la section financiere" in flag for flag in result["risk_flags"])
    assert any("13500.00" in warning for warning in result["warnings"])


def test_detailed_format_warns_when_detailed_sections_are_missing():
    demande = {
        "format_offre": "cahier_des_charges",
        "systemes_concernes": [],
    }
    draft = """Objet : Offre
| Nature Prestation | Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|---|
| Developpement | API | 10 J/H | 2 semaines |
Veuillez agreer, Monsieur, nos salutations.
"""

    result = validate_draft(draft, demande)

    assert result["structure"]["format cahier des charges"] is False
    assert any("format cahier des charges" in warning for warning in result["warnings"])


def test_structured_format_validation_rejects_duplicate_detailed_sections():
    demande = {"format_offre": "cahier_des_charges", "systemes_concernes": []}
    draft = """Objet : Offre
## Integration
Texte.
## Integration
Autre texte.
| Nature Prestation | Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|---|
| Developpement | API | 10 J/H | 2 semaines |
Veuillez agreer, Monsieur, nos salutations.
"""
    structure = {
        "sections": [
            {"title": "Integration", "paragraphs": ["Texte."]},
            {"title": "Integration", "paragraphs": ["Autre texte."]},
        ]
    }

    result = validate_draft(draft, demande, structure)

    assert result["format_validation"]["passed"] is False
    assert any("sections distinctes" in warning for warning in result["warnings"])


def test_structured_format_validation_rejects_overexpanded_simple_offer():
    demande = {"format_offre": "simple", "systemes_concernes": []}
    structure = {
        "sections": [
            {"title": f"Section {index}", "paragraphs": ["Texte."]}
            for index in range(3)
        ]
    }

    result = validate_draft(
        "Objet : Offre\n| Nature Prestation | Designation | Nombre de jours/Homme | Delais de realisation |\nVeuillez agreer.",
        demande,
        structure,
    )

    assert result["format_validation"]["passed"] is False
    assert any("une seule section concise" in warning for warning in result["warnings"])
    assert result["blocking_warnings"] == []


def test_requirement_audit_failures_block_the_draft():
    result = validate_draft(
        "Objet : Offre\n| Nature Prestation | Designation | Nombre de jours/Homme | Delais de realisation |\nVeuillez agreer.",
        {"format_offre": "simple", "systemes_concernes": []},
        {"sections": [{"title": "Integration", "paragraphs": ["Texte."]}]},
        {
            "missing_ids": ["R2"],
            "unsupported_claims": ["Delai ferme de deux semaines"],
        },
    )

    assert result["passed"] is False
    assert any("R2" in warning for warning in result["warnings"])
    assert any("Delai ferme" in warning for warning in result["warnings"])
    assert len(result["blocking_warnings"]) == 2


def test_commercial_financial_prose_and_internal_details_are_always_blocking():
    draft = """Objet : Offre API
Le prix sera confirme sur devis apres validation du budget.
Le profil DEV est retenu selon notre estimation interne.
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Charge globale | 5 J/H | 5 jours |
Veuillez agreer, Monsieur, nos salutations.
"""
    result = validate_draft(
        draft,
        {"format_offre": "simple", "systemes_concernes": []},
        {"resolved_offer_type": "commercial", "sections": [{"title": "Perimetre"}]},
        {"engineer_authorized_revision": True},
    )

    assert any("aucun element financier" in item for item in result["blocking_warnings"])
    assert any("estimation internes" in item for item in result["blocking_warnings"])


def test_invalid_technical_structure_is_blocking():
    result = validate_draft(
        "Objet : Offre\n| Designation | Nombre de jours/Homme | Delais de realisation |\nVeuillez agreer.",
        {"format_offre": "cahier_des_charges", "systemes_concernes": []},
        {"resolved_offer_type": "technical", "sections": [{"title": "Perimetre"}]},
    )

    assert result["blocking_warnings"]


def test_semantic_decomposition_failures_block_the_draft():
    result = validate_draft(
        "Objet : Offre\n| Designation | Nombre de jours/Homme | Delais de realisation |\nVeuillez agreer.",
        {"format_offre": "simple", "systemes_concernes": []},
        {"sections": [{"title": "Perimetre", "paragraphs": ["Texte."]}]},
        {
            "missing_ids": [],
            "unsupported_claims": [],
            "decomposition_issues": ["T1: copie exacte de l'exigence R1"],
            "estimation_issues": [],
        },
    )

    assert any("Decomposition technique invalide" in warning for warning in result["blocking_warnings"])


def test_engineer_authorized_revision_keeps_semantic_warnings_nonblocking():
    result = validate_draft(
        "Objet : Offre\n| Designation | Nombre de jours/Homme | Delais de realisation |\nVeuillez agreer.",
        {"format_offre": "simple", "systemes_concernes": ["LDAP"]},
        {"sections": [{"title": "Libre", "paragraphs": ["Texte libre."]}]},
        {
            "missing_ids": ["R1"],
            "unsupported_claims": ["Engagement ajoute par l'ingenieur"],
            "engineer_authorized_revision": True,
        },
    )

    assert result["warnings"]
    assert result["blocking_warnings"] == []


def test_foreign_and_inline_prices_are_blocking():
    draft = """Objet : Offre API
### Perimetre de la prestation
Gateway API : 10 000 EUR HT.
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Gateway API | 20 J/H | 4 semaines |
Veuillez agreer, Madame, Monsieur, nos salutations.
"""

    result = validate_draft(
        draft,
        {"format_offre": "simple", "systemes_concernes": []},
        {"sections": [{"title": "Perimetre", "paragraphs": ["Gateway API."]}]},
    )

    assert any("devise etrangere" in warning for warning in result["blocking_warnings"])
    assert any("hors de la section financiere" in warning for warning in result["blocking_warnings"])


def test_delivery_echeance_is_not_mistaken_for_a_payment_condition():
    draft = """Objet : Offre portail
### Perimetre de la prestation
La mise en production respectera les echeances de realisation envisagees.
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Portail | 20 J/H | 4 semaines |
Veuillez agreer, Madame, Monsieur, nos salutations.
"""

    result = validate_draft(
        draft,
        {
            "format_offre": "simple",
            "systemes_concernes": [],
            "prestations_demandees": ["Proposer les delais de realisation"],
        },
        {"sections": [{"title": "Perimetre", "paragraphs": ["Portail."]}]},
    )

    assert not any(
        "conditions de paiement" in warning
        for warning in result["blocking_warnings"]
    )


def test_actual_unsourced_payment_conditions_remain_blocking():
    draft = """Objet : Offre portail
### Perimetre de la prestation
Developpement du portail demande.
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Portail | 20 J/H | 4 semaines |
### Conditions de paiement
Paiement a 30 jours.
Veuillez agreer, Madame, Monsieur, nos salutations.
"""

    result = validate_draft(
        draft,
        {"format_offre": "simple", "systemes_concernes": []},
        {"sections": [{"title": "Perimetre", "paragraphs": ["Portail."]}]},
    )

    assert any(
        "conditions de paiement" in warning
        for warning in result["blocking_warnings"]
    )


@pytest.mark.parametrize(
    "wording",
    [
        "Echeance de realisation fixee apres cadrage.",
        "Echeance de livraison a confirmer.",
        "Echeancier de livraison previsionnel.",
        "Le reglement applicable au portail doit etre respecte.",
        "Synchronisation avec le systeme Mobile Payment.",
    ],
)
def test_nonpayment_wording_never_triggers_payment_block(wording):
    draft = f"""Objet : Offre portail
### Perimetre de la prestation
{wording}
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Portail | 20 J/H | 4 semaines |
Veuillez agreer, Madame, Monsieur, nos salutations.
"""

    result = validate_draft(
        draft,
        {"format_offre": "simple", "systemes_concernes": []},
        {"sections": [{"title": "Perimetre", "paragraphs": [wording]}]},
    )

    assert not any(
        "conditions de paiement" in warning
        for warning in result["blocking_warnings"]
    )


@pytest.mark.parametrize(
    "wording",
    [
        "Conditions de paiement : 50 % a la commande.",
        "Conditions de reglement : 50 % a la commande.",
        "Reglement a 30 jours.",
        "Acompte de 20 % puis solde a la livraison.",
    ],
)
def test_concrete_source_payment_terms_are_recognized(wording):
    assert demand_has_explicit_payment_terms({"contenu": wording}) is True


@pytest.mark.parametrize(
    "demande",
    [
        {"prestations_demandees": ["Proposer les conditions de paiement"]},
        {"contenu": "Aucune condition de paiement ne doit etre ajoutee."},
        {"contenu": "Ne pas ajouter de conditions de reglement."},
        {"systemes_concernes": ["Mobile Payment"]},
        {"contenu": "Respecter l'echeance de livraison."},
    ],
)
def test_source_without_concrete_payment_terms_does_not_authorize_them(demande):
    assert demand_has_explicit_payment_terms(demande) is False


def test_mobile_payment_system_does_not_authorize_invented_payment_terms():
    draft = """Objet : Offre portail
**Systemes concernes :** Mobile Payment.
### Perimetre de la prestation
Developpement du portail demande.
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Portail | 20 J/H | 4 semaines |
### Conditions de paiement
Paiement a 30 jours.
Veuillez agreer, Madame, Monsieur, nos salutations.
"""

    result = validate_draft(
        draft,
        {"format_offre": "simple", "systemes_concernes": ["Mobile Payment"]},
        {"sections": [{"title": "Perimetre", "paragraphs": ["Portail."]}]},
    )

    assert any(
        "conditions de paiement" in warning
        for warning in result["blocking_warnings"]
    )


def test_engineer_revision_cannot_bypass_unsourced_payment_protection():
    draft = """Objet : Offre portail
### Perimetre de la prestation
Developpement du portail demande.
| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Portail | 20 J/H | 4 semaines |
### Conditions de paiement
Reglement a 30 jours.
Veuillez agreer, Madame, Monsieur, nos salutations.
"""

    result = validate_draft(
        draft,
        {"format_offre": "simple", "systemes_concernes": []},
        {"sections": [{"title": "Perimetre", "paragraphs": ["Portail."]}]},
        {"engineer_authorized_revision": True},
    )

    assert any(
        "conditions de paiement" in warning
        for warning in result["blocking_warnings"]
    )
