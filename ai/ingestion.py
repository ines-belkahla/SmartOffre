"""Extract source-aware PDF and DOCX blocks, using OCR only when needed."""
import io
from hashlib import sha256
from mimetypes import guess_type
import re
from pathlib import Path

import pdfplumber
from pdf2image import convert_from_path
from docx import Document as WordDocument
from docx.document import Document as WordDocumentType
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from .evidence_schemas import SourceBlock, SourceDocument
from .llm_client import transcrire_image

CHARACTERS_PER_PAGE_THRESHOLD = 40  # below this, there is basically no text layer at all
RASTERIZATION_DPI = 200

# Common short French function words. Real French prose has a fairly
# high, predictable density of these; garbled/corrupted OCR text
# disproportionately mangles exactly these short common words first, so
# their density collapses even when the total character count looks
# normal. This is a simple, dependency-free way to catch "there is text,
# but it's junk" without needing a full language model call just to
# check ingestion quality.
FRENCH_FUNCTION_WORDS = {
    "le", "la", "les", "de", "des", "du", "un", "une", "et", "est", "dans",
    "pour", "avec", "sur", "par", "que", "qui", "ce", "cette", "sont", "au",
    "aux", "en", "son", "sa", "ses", "ne", "pas", "plus", "ou", "mais", "a",
}
MIN_FUNCTION_WORD_RATIO = 0.08

# Characters allowed inside a single whitespace-delimited token of clean
# French business text: letters (accented included via \w with unicode),
# digits, and common punctuation actually seen in these documents
# (dates, references, currency, "UniB@nk"-style product names).
# Anything else in a token (^, £, \, |, stray >, ...) is a strong signal
# of OCR corruption, since those characters just don't occur in normal
# French prose.
_ALLOWED_TOKEN_PATTERN = re.compile(r"^[\w.,;:'\-()°%€@/&]+$", re.UNICODE)
MAX_SUSPICIOUS_TOKEN_RATIO = 0.05


def _function_word_ratio_is_healthy(text: str) -> bool:
    words = re.findall(r"[a-zàâäéèêëïîôöùûüÿœç]+", text.lower())
    if len(words) < 20:
        return False
    function_word_count = sum(1 for w in words if w in FRENCH_FUNCTION_WORDS)
    return (function_word_count / len(words)) >= MIN_FUNCTION_WORD_RATIO


def _suspicious_token_ratio_is_healthy(text: str) -> bool:
    tokens = text.split()
    if len(tokens) < 15:
        return False
    suspicious = sum(1 for t in tokens if not _ALLOWED_TOKEN_PATTERN.match(t))
    return (suspicious / len(tokens)) <= MAX_SUSPICIOUS_TOKEN_RATIO


def _looks_like_real_french(text: str) -> bool:
    """Returns False for garbled/corrupted text even when it has plenty
    of characters -- see module docstring for why two signals are used
    together rather than just one."""
    return _function_word_ratio_is_healthy(text) and _suspicious_token_ratio_is_healthy(text)


def _image_to_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _extract_pdf_blocks(chemin: Path) -> list[SourceBlock]:
    with pdfplumber.open(chemin) as pdf:
        page_texts = [page.extract_text() or "" for page in pdf.pages]

    usable_pages = [
        len(text.strip()) >= CHARACTERS_PER_PAGE_THRESHOLD and _looks_like_real_french(text)
        for text in page_texts
    ]
    failed_indexes = [index for index, usable in enumerate(usable_pages) if not usable]
    failed_images = {}
    for index in failed_indexes:
        failed_images[index] = convert_from_path(
            chemin,
            dpi=RASTERIZATION_DPI,
            first_page=index + 1,
            last_page=index + 1,
        )[0]
    for position, index in enumerate(failed_indexes):
        keep_alive = 0 if position == len(failed_indexes) - 1 else "5m"
        page_texts[index] = transcrire_image(
            _image_to_bytes(failed_images.pop(index)),
            keep_alive=keep_alive,
        )
    return [
        SourceBlock(
            block_id=f"pdf:p{index + 1}",
            kind="ocr_page" if index in failed_indexes else "native_page",
            page=index + 1,
            text=text.strip() or "[page sans texte lisible]",
        )
        for index, text in enumerate(page_texts)
    ]


def _iter_word_body(document: WordDocumentType):
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield "paragraph", Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield "table", Table(child, document)


def _extract_docx_blocks(chemin: Path) -> list[SourceBlock]:
    document = WordDocument(chemin)
    blocks: list[SourceBlock] = []
    index = 1
    for kind, item in _iter_word_body(document):
        if kind == "paragraph":
            text = " ".join(item.text.split())
            if text:
                blocks.append(SourceBlock(block_id=f"docx:b{index}", kind="paragraph", text=text))
                index += 1
            continue
        for row in item.rows:
            cells = [" ".join(cell.text.split()) for cell in row.cells]
            if any(cells):
                blocks.append(SourceBlock(
                    block_id=f"docx:b{index}",
                    kind="table_row",
                    text="\t".join(cells),
                ))
                index += 1
    for section_number, section in enumerate(document.sections, start=1):
        for location, paragraphs in (
            ("header", section.header.paragraphs),
            ("footer", section.footer.paragraphs),
        ):
            for paragraph_number, paragraph in enumerate(paragraphs, start=1):
                text = " ".join(paragraph.text.split())
                if text:
                    blocks.append(SourceBlock(
                        block_id=f"docx:{location}{section_number}:{paragraph_number}",
                        kind=location,
                        text=text,
                    ))
    if not blocks:
        raise ValueError(f"No readable text or table data found in {chemin.name}")
    return blocks


def extraire_blocs(chemin: Path) -> list[SourceBlock]:
    suffix = chemin.suffix.casefold()
    if suffix == ".pdf":
        return _extract_pdf_blocks(chemin)
    if suffix == ".docx":
        return _extract_docx_blocks(chemin)
    raise ValueError(f"Unsupported document type {suffix or '(none)'}; expected PDF or DOCX")


def extraire_document_source(chemin: Path) -> SourceDocument:
    content = chemin.read_bytes()
    media_type = guess_type(chemin.name)[0] or "application/octet-stream"
    return SourceDocument(
        source_file_name=chemin.name,
        source_path=chemin.as_posix(),
        source_sha256=sha256(content).hexdigest(),
        media_type=media_type,
        blocks=extraire_blocs(chemin),
    )


def extraire_texte(chemin: Path) -> str:
    """Compatibility API used by the current demande/offer pipeline."""
    return "\n\n".join(block.text for block in extraire_blocs(chemin))
