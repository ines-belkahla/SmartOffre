"""Safe temporary storage for uploaded PDFs."""
import re
import uuid
from contextlib import contextmanager
from pathlib import Path

from .paths import TMP_DIR


@contextmanager
def temporary_uploaded_pdf(
    content: bytes, original_name: str, directory: Path = TMP_DIR
):
    directory.mkdir(parents=True, exist_ok=True)
    source_name = Path(original_name).name
    safe_stem = re.sub(r"[^\w.-]+", "_", Path(source_name).stem).strip("._") or "upload"
    path = directory / f"{uuid.uuid4().hex}_{safe_stem}.pdf"
    path.write_bytes(content)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)
