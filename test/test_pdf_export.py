from io import BytesIO

import pdfplumber

from ai.pdf_export import texte_vers_pdf


def test_pdf_export_uses_formal_letterhead_and_offer_metadata():
    content = """Objet : Offre de portail client

Monsieur le Directeur General,

Nous proposons le developpement du portail demande.

### Perimetre de la prestation

Le portail couvre la consultation et les notifications.

### Estimation des charges et delais

| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Developpement du portail | 8 J/H | 5 jours calendaires |

[Nom]
[Poste]
"""

    result = texte_vers_pdf(
        "Offre portail",
        content,
        reference="OFF-000042",
        date_text="06/08/2026",
        client="Banque Tunisienne de Solidarite",
    )

    assert result.startswith(b"%PDF")
    with pdfplumber.open(BytesIO(result)) as document:
        text = "\n".join(page.extract_text() or "" for page in document.pages)

    assert "Manager Partner Software" in text
    assert "Ref : OFF-000042" in text
    assert "Tunis, le 06/08/2026" in text
    assert "Le Directeur General de la Banque Tunisienne de Solidarite" in text
    assert "Objet : Offre de portail client" in text
    assert "Developpement du portail" in text
    assert "OFFRE COMMERCIALE" not in text


def test_pdf_keeps_table_header_and_first_row_together_after_page_break():
    long_body = "\n\n".join(
        f"Paragraphe {index} : " + "contenu detaille " * 16
        for index in range(1, 14)
    )
    content = f"""Objet : Offre detaillee

Monsieur le Directeur General,

{long_body}

### Estimation des charges et delais

| Designation | Nombre de jours/Homme | Delais de realisation |
|---|---|---|
| Developpement du portail | 8 J/H | 5 jours calendaires |
| Tests du portail | 3 J/H | 2 jours calendaires |
"""

    result = texte_vers_pdf("Offre", content, reference="OFF-2", client="BTS")
    with pdfplumber.open(BytesIO(result)) as document:
        pages = [page.extract_text() or "" for page in document.pages]

    assert len(pages) > 1
    table_page = next(page for page in pages if "Estimation des charges et delais" in page)
    assert "Designation" in table_page
    assert "Nombre de" in table_page
    assert "jours/Homme" in table_page
    assert "Developpement du portail" in table_page
