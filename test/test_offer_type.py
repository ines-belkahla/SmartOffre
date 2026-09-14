from ai.offer_structure import HierarchicalOffer, render_offer
from ai.offer_type import resolve_offer_type


def _commercial_offer() -> HierarchicalOffer:
    return HierarchicalOffer.model_validate({
        "objet": "Integration API",
        "salutation": "Monsieur le Directeur General,",
        "introduction": ["Notre proposition couvre le besoin exprime."],
        "sections": [{
            "section_id": "S1",
            "title": "Perimetre",
            "paragraphs": ["La prestation couvre l'integration demandee."],
            "covered_requirement_ids": ["R1"],
        }],
        "effort_rows": [{
            "nature": "Integration",
            "designation": "Integration de l API",
            "task_ids": ["T1"],
            "profile_code": "INTEGRATION",
            "profile_explanation": "Ingenieur integration pour les echanges entre systemes",
            "estimation_explanation": "Estimation interne fondee sur la complexite de l interface",
            "jours_homme": 5,
            "delai": "5 jours calendaires",
        }],
        "requested_offer_type": "commercial",
        "resolved_offer_type": "commercial",
        "offer_type_rationale": ["Type commercial choisi par l utilisateur"],
        "include_financial_section": True,
        "financial_table": True,
        "financial_row_price": 1000,
        "payment_conditions": ["Paiement a la livraison"],
    })


def test_offer_type_auto_detection_and_explicit_override() -> None:
    resolved, rationale = resolve_offer_type(
        "Merci de fournir une offre technique avec les specifications fonctionnelles."
    )
    assert resolved == "technical"
    assert any("specifications fonctionnelles" in item for item in rationale)

    resolved, rationale = resolve_offer_type("Architecture technique detaillee", "commercial")
    assert resolved == "commercial"
    assert rationale == ["Type commercial choisi par l'utilisateur"]


def test_commercial_offer_shows_prestations_but_keeps_internal_data_out_of_render() -> None:
    offer = _commercial_offer()
    rendered = render_offer(offer, daily_rate=340, currency="DT")

    assert offer.include_financial_section is False
    assert offer.payment_conditions == []
    assert "Offre financiere" not in rendered
    assert "DT" not in rendered
    assert "INTEGRATION" not in rendered
    assert "Estimation interne" not in rendered
    assert "T1" not in rendered
    assert "Integration de l API" in rendered
    assert "Charge globale de realisation" in rendered
    assert "5 J/H" in rendered
