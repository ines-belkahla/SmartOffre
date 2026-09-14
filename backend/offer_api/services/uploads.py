from pathlib import Path
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree

from fastapi import HTTPException, UploadFile

PDF_CONTENT_TYPES = {"application/pdf", "application/octet-stream"}
DOCX_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
    "application/zip",
}
READ_CHUNK_SIZE = 1024 * 1024


async def read_validated_pdf(file: UploadFile, max_bytes: int) -> tuple[bytes, str]:
    name = Path(file.filename or "document.pdf").name
    if not name.lower().endswith(".pdf") or file.content_type not in PDF_CONTENT_TYPES:
        raise HTTPException(status_code=422, detail="Seuls les fichiers PDF sont acceptés")

    chunks: list[bytes] = []
    size = 0
    while chunk := await file.read(READ_CHUNK_SIZE):
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(status_code=413, detail="Le fichier PDF dépasse la taille autorisée")
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=422, detail="Le fichier PDF est vide")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=422, detail="Le contenu du fichier n'est pas un PDF valide")
    return content, name


async def read_validated_docx(
    file: UploadFile,
    max_bytes: int,
    max_uncompressed_bytes: int,
    max_entries: int,
) -> tuple[bytes, str]:
    name = Path(file.filename or "document.docx").name
    if not name.lower().endswith(".docx") or file.content_type not in DOCX_CONTENT_TYPES:
        raise HTTPException(status_code=422, detail="Seuls les fichiers DOCX sans macro sont acceptés")

    chunks: list[bytes] = []
    size = 0
    while chunk := await file.read(READ_CHUNK_SIZE):
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(status_code=413, detail="Le fichier DOCX dépasse la taille autorisée")
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=422, detail="Le fichier DOCX est vide")

    try:
        with ZipFile(BytesIO(content)) as package:
            entries = package.infolist()
            if len(entries) > max_entries:
                raise HTTPException(status_code=422, detail="Le document contient trop de fichiers internes")
            names = {entry.filename.replace("\\", "/") for entry in entries}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise HTTPException(status_code=422, detail="Le contenu du fichier n'est pas un DOCX valide")
            total_uncompressed = 0
            for entry in entries:
                normalized = entry.filename.replace("\\", "/")
                parts = Path(normalized).parts
                if normalized.startswith("/") or ".." in parts:
                    raise HTTPException(status_code=422, detail="Le document contient un chemin interne dangereux")
                total_uncompressed += entry.file_size
                if total_uncompressed > max_uncompressed_bytes:
                    raise HTTPException(status_code=422, detail="Le document décompressé dépasse la taille autorisée")
                if entry.compress_size and entry.file_size / entry.compress_size > 200:
                    raise HTTPException(status_code=422, detail="Le document présente un taux de compression dangereux")
                lowered = normalized.lower()
                if lowered.endswith("vbaproject.bin") or lowered.startswith("word/embeddings/"):
                    raise HTTPException(status_code=422, detail="Les macros et objets incorporés ne sont pas acceptés")
                if lowered.startswith("word/afchunk"):
                    raise HTTPException(status_code=422, detail="Les contenus externes incorporés ne sont pas acceptés")
            for relationship_name in (item for item in names if item.lower().endswith(".rels")):
                try:
                    relationships = ElementTree.fromstring(package.read(relationship_name))
                except ElementTree.ParseError as error:
                    raise HTTPException(status_code=422, detail="Les relations internes du DOCX sont invalides") from error
                if any(
                    relationship.attrib.get("TargetMode", "").lower() == "external"
                    for relationship in relationships
                ):
                    raise HTTPException(status_code=422, detail="Les relations externes ne sont pas acceptées")
    except BadZipFile as error:
        raise HTTPException(status_code=422, detail="Le contenu du fichier n'est pas un DOCX valide") from error
    return content, name
