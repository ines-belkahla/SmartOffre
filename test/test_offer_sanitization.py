from ai.offer_structure import sanitize_offer_content, sanitize_offer_title


def test_internal_notices_are_removed_from_client_content():
    content = """Brouillon genere automatiquement - a verifier avant envoi

Objet : Offre de services

### Perimetre

Le contenu client reste present.

Avertissement : controle interne uniquement
"""

    cleaned = sanitize_offer_content(content)

    assert "Brouillon" not in cleaned
    assert "Avertissement" not in cleaned
    assert "Offre de services" not in cleaned
    assert "Objet : Proposition commerciale" in cleaned
    assert "Le contenu client reste present." in cleaned


def test_generic_service_title_is_replaced():
    assert sanitize_offer_title("Offre de services") == "Proposition commerciale"
