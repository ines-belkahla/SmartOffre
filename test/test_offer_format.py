from ai.offer_format import classify_offer_format
from ai.schemas import Document


def test_explicit_cahier_des_charges_is_classified_directly():
    format_offre, signals = classify_offer_format(
        "La presente offre constitue un cahier des charges detaille."
    )

    assert format_offre == "cahier_des_charges"
    assert signals == ["mention explicite: cahier des charges"]


def test_explicit_detailed_technical_offer_selects_detailed_format():
    format_offre, signals = classify_offer_format(
        "Nous sollicitons une offre financière et une offre technique très développée et détaillée."
    )

    assert format_offre == "cahier_des_charges"
    assert signals == ["demande explicite: offre technique detaillee"]


def test_multiple_structural_signals_select_detailed_format():
    format_offre, signals = classify_offer_format(
        "Specifications fonctionnelles. Architecture technique. "
        "Criteres d'acceptation et plan de recette."
    )

    assert format_offre == "cahier_des_charges"
    assert len(signals) >= 3


def test_length_without_detailed_structure_remains_simple():
    format_offre, signals = classify_offer_format(
        "Nous proposons une prestation de maintenance. " * 200
    )

    assert format_offre == "simple"
    assert signals == []


def test_existing_documents_without_label_remain_valid():
    document = Document.model_validate({
        "document_id": "1",
        "fichier_source": "legacy.json",
        "type": "offre",
        "categorie": "offre_service",
    })

    assert document.format_offre == "indetermine"
