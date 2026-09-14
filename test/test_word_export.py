from io import BytesIO

from docx import Document

from ai.word_export import texte_vers_word


def test_word_export_preserves_detailed_heading_depth_and_footer():
    content = """Objet : Evolution du portail

### 1 Perimetre des travaux

Le perimetre couvre les evolutions demandees.

#### 1.1 Gestion des demandes

- Le statut de traitement est restitue.

### Estimation des charges et delais

Les estimations restent indicatives.

[Nom]
[Poste]"""

    document = Document(BytesIO(texte_vers_word("Evolution du portail", content)))
    paragraphs = {
        paragraph.text: paragraph.style.name
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    }

    assert paragraphs["1 Perimetre des travaux"] == "Heading 2"
    assert paragraphs["1.1 Gestion des demandes"] == "Heading 3"
    assert paragraphs["Le statut de traitement est restitue."] == "List Bullet"
    assert "[Nom]" in paragraphs
    assert "[Poste]" in paragraphs
