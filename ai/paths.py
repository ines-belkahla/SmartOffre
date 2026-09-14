"""Application resource paths shared by the AI pipeline."""
import os
from pathlib import Path

PROJECT_ROOT = Path(
    os.getenv("OFFER_APP_PROJECT_ROOT", Path(__file__).resolve().parent.parent)
).resolve()
CATEGORIES_FILE = PROJECT_ROOT / "categories.json"
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
LOGS_DIR = DATA_DIR / "logs"
TMP_DIR = DATA_DIR / "tmp"
REFERENCE_DIR = DATA_DIR / "reference"
EVIDENCE_DIR = DATA_DIR / "evidence"
