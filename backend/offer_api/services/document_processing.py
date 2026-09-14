from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore, Lock

from docx import Document

_conversion_lock = Lock()
_conversion_semaphore: BoundedSemaphore | None = None
_conversion_limit = 0


class ConversionUnavailableError(RuntimeError):
    pass


def extract_docx(content: bytes) -> tuple[str, dict[str, str]]:
    document = Document(BytesIO(content))
    blocks: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if text:
            blocks.append(text)
    for table in document.tables:
        for row in table.rows:
            values = [cell.text.strip() for cell in row.cells]
            if any(values):
                blocks.append(" | ".join(values))
    for section in document.sections:
        for container in (section.header, section.footer):
            for paragraph in container.paragraphs:
                text = paragraph.text.strip()
                if text:
                    blocks.append(text)
    text = "\n".join(blocks)
    candidate: dict[str, str] = {}
    patterns = {
        "client": r"(?:client|customer)\s*[:\-]\s*([^\n|]{2,120})",
        "montant": r"(?:montant|prix|total)\s*[:\-]?\s*([0-9][0-9\s.,]*(?:€|EUR)?)",
        "duree": r"(?:dur[ée]e|d[ée]lai)\s*[:\-]\s*([^\n|]{1,80})",
        "ressources": r"(?:ressources?|effectif)\s*[:\-]\s*([^\n|]{1,80})",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            candidate[key] = match.group(1).strip()
    if blocks:
        candidate["titre"] = blocks[0][:500]
    return text, candidate


def extract_docx_policy_text(content: bytes) -> str:
    """Extract text from all Word/package XML parts for content-policy checks."""
    visible_text, _ = extract_docx(content)
    blocks = [visible_text]
    try:
        with ZipFile(BytesIO(content)) as package:
            for name in package.namelist():
                if not name.endswith(".xml") or not (
                    name.startswith("word/") or name.startswith("docProps/")
                ):
                    continue
                try:
                    root = ElementTree.fromstring(package.read(name))
                except ElementTree.ParseError:
                    continue
                text = " ".join(part.strip() for part in root.itertext() if part.strip())
                if text:
                    blocks.append(text)
    except BadZipFile:
        return visible_text
    return "\n".join(blocks)


def client_document_policy_issues(text: str, offer_type: str) -> list[str]:
    """Fail closed when an uploaded client document exposes internal data or money."""
    issues = []
    if re.search(
        r"(?i)\b(?:profile_code|profile_explanation|estimation_basis|"
        r"estimation_explanation|task_id|precedent_document_id|resultat_attendu)\b|"
        r"details? internes? de l['’]estimation|decomposition (?:interne|des travaux)|"
        r"\b(?:profil|profile)\s+(?:DEV|METIER|DBE|INFRA|INTEGRATION|SECURITY|"
        r"QA|DEVOPS|ARCH|PM)\b|\bestimation interne\b",
        text,
    ):
        issues.append("Le document contient des donnees d'estimation internes.")
    if offer_type == "commercial" and re.search(
        r"(?i)(?:\boffre financiere\b|\bconditions? de paiement\b|"
        r"\b(?:prix|montant|budget|tarif|taux journalier|cout|devis|total ht|"
        r"tva|remise|honoraires|facturation|acompte)\b|"
        r"€|\$|\b(?:eur|usd|dt|tnd|dinars?)\b)",
        text,
    ):
        issues.append("Une offre commerciale ne peut contenir aucun element financier.")
    return issues


def convert_docx_to_pdf(
    docx_path: Path,
    command: str,
    timeout_seconds: int,
    concurrency: int,
) -> bytes:
    semaphore = _get_conversion_semaphore(concurrency)
    with semaphore, TemporaryDirectory(prefix="offer-conversion-") as temporary:
        root = Path(temporary)
        output = root / "output"
        profile = root / "profile"
        output.mkdir()
        profile.mkdir()
        try:
            result = subprocess.run(
                [
                    command,
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nolockcheck",
                    "--nofirststartwizard",
                    f"-env:UserInstallation={profile.as_uri()}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(output),
                    str(docx_path),
                ],
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ConversionUnavailableError("La conversion PDF est indisponible") from error
        pdf_path = output / f"{docx_path.stem}.pdf"
        if result.returncode != 0 or not pdf_path.is_file():
            raise ConversionUnavailableError("La conversion PDF a échoué")
        content = pdf_path.read_bytes()
        if not content.startswith(b"%PDF-"):
            raise ConversionUnavailableError("Le convertisseur a produit un PDF invalide")
        return content


def add_word_comments(content: bytes, comments: list[tuple[str | None, str, str]]) -> bytes:
    document = Document(BytesIO(content))
    fallback: list[str] = []
    for selected_text, comment, author in comments:
        target_runs = None
        if selected_text:
            needle = selected_text.casefold()
            for paragraph in document.paragraphs:
                if needle in paragraph.text.casefold() and paragraph.runs:
                    target_runs = paragraph.runs
                    break
        if target_runs:
            document.add_comment(target_runs, text=comment, author=author, initials="DIR")
        else:
            fallback.append(f"{author}: {comment}")
    if fallback:
        document.add_heading("Commentaires de la direction", level=1)
        for comment in fallback:
            paragraph = document.add_paragraph(comment)
            document.add_comment(paragraph.runs, text=comment, author="Direction", initials="DIR")
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def _get_conversion_semaphore(limit: int) -> BoundedSemaphore:
    global _conversion_limit, _conversion_semaphore
    with _conversion_lock:
        if _conversion_semaphore is None or _conversion_limit != limit:
            _conversion_limit = limit
            _conversion_semaphore = BoundedSemaphore(limit)
        return _conversion_semaphore
