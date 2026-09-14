"""
Command-line extraction:
    python -m ai.cli data/raw/demandes/ --type demande
    python -m ai.cli data/raw/offres/ --type offre
    python -m ai.cli data/raw/offres/one_file.pdf --type offre

The shared helpers are also used by the application for category loading,
    ID allocation and atomic writes for offline corpus preparation.
"""
import argparse
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .evidence_schemas import EvidenceDocument
from .extract import apply_evidence_feedback, extract_evidence_document, extraire_document
from .paths import CATEGORIES_FILE, EVIDENCE_DIR, PROCESSED_DIR

OUTPUT_DIR = PROCESSED_DIR
ID_ALLOCATION_LOCK = OUTPUT_DIR / ".id-allocation.lock"
ID_LOCK_TIMEOUT = 10.0
ID_LOCK_STALE_AFTER = 60.0


def charger_categories() -> list[str]:
    if CATEGORIES_FILE.exists():
        return json.loads(CATEGORIES_FILE.read_text(encoding="utf-8"))
    return []


def _used_numeric_ids() -> set[int]:
    used = {int(p.stem) for p in OUTPUT_DIR.glob("*.json") if p.stem.isdigit()}
    for reservation in OUTPUT_DIR.glob(".id-*.reserved"):
        value = reservation.name.removeprefix(".id-").removesuffix(".reserved")
        if value.isdigit():
            used.add(int(value))
    return used


@contextmanager
def reserver_ids(count: int = 1):
    """Reserve numeric IDs across concurrent offline import processes."""
    if count < 1:
        raise ValueError("count must be at least 1")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + ID_LOCK_TIMEOUT
    while True:
        try:
            with ID_ALLOCATION_LOCK.open("x", encoding="utf-8") as lock_file:
                lock_file.write(f"{os.getpid()} {time.time()}")
            break
        except FileExistsError:
            try:
                age = time.time() - ID_ALLOCATION_LOCK.stat().st_mtime
                if age > ID_LOCK_STALE_AFTER:
                    ID_ALLOCATION_LOCK.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError("Could not acquire the document ID allocation lock")
            time.sleep(0.05)

    reservations: list[Path] = []
    try:
        used = _used_numeric_ids()
        next_id = max(used, default=0) + 1
        ids: list[str] = []
        while len(ids) < count:
            if next_id not in used:
                reservation = OUTPUT_DIR / f".id-{next_id}.reserved"
                reservation.touch(exist_ok=False)
                reservations.append(reservation)
                ids.append(str(next_id))
            next_id += 1
    except Exception:
        for reservation in reservations:
            reservation.unlink(missing_ok=True)
        raise
    finally:
        ID_ALLOCATION_LOCK.unlink(missing_ok=True)

    try:
        yield ids
    finally:
        for reservation in reservations:
            reservation.unlink(missing_ok=True)


def ecrire_json_atomique(path: Path, data: dict) -> None:
    """Write complete JSON, then atomically replace the destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Extract business documents into reviewable JSON.")
    parser.add_argument("chemin", help="A PDF/DOCX file, or a folder to process")
    parser.add_argument("--type", choices=["demande", "offre", "auto"])
    parser.add_argument("--recursive", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--review-status", choices=["confirmed", "rejected"])
    parser.add_argument("--review-note")
    args = parser.parse_args()

    target = Path(args.chemin)
    if args.review_status:
        evidence = EvidenceDocument.model_validate_json(target.read_text(encoding="utf-8"))
        if (
            args.review_status == "confirmed"
            and evidence.extraction_issues
            and evidence.reviewed_payload is None
        ):
            raise ValueError(
                "Resolve extraction_issues and provide reviewed_payload before confirmation"
            )
        reviewed = apply_evidence_feedback(
            evidence,
            args.review_status,
            args.review_note,
            evidence.reviewed_payload or evidence.payload
            if args.review_status == "confirmed" else None,
        )
        ecrire_json_atomique(target, reviewed.model_dump(mode="json"))
        print(f"Reviewed {target.name}: {args.review_status}")
        return
    if args.type is None:
        parser.error("--type is required unless --review-status is used")
    if target.is_file():
        files = [target]
    else:
        pattern = "**/*" if args.recursive else "*"
        files = sorted(
            path for path in target.glob(pattern)
            if path.is_file() and path.suffix.casefold() in {".pdf", ".docx"}
        )
    if not files:
        print(f"No PDF or DOCX found in {target}", file=sys.stderr)
        return

    categories = charger_categories()
    if args.type != "auto" and not args.dry_run:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    dry_run_results = []
    for file in files:
        if not args.dry_run:
            print(f"Extracting ({args.type}): {file.name}")
        try:
            if args.type == "auto":
                evidence = extract_evidence_document(file)
                if args.dry_run:
                    dry_run_results.append(evidence.model_dump(mode="json"))
                    continue
                EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
                output_path = EVIDENCE_DIR / f"{evidence.source.source_sha256}.json"
                if output_path.exists():
                    existing = EvidenceDocument.model_validate_json(
                        output_path.read_text(encoding="utf-8")
                    )
                    if existing.review_status != "candidate":
                        evidence = evidence.model_copy(update={
                            "review_status": existing.review_status,
                            "reviewed_payload": existing.reviewed_payload,
                            "feedback_note": existing.feedback_note,
                        })
                ecrire_json_atomique(output_path, evidence.model_dump(mode="json"))
            else:
                if args.dry_run:
                    doc = extraire_document(file, args.type, categories, document_id=str(uuid.uuid4()))
                    dry_run_results.append(doc.model_dump(mode="json"))
                    continue
                with reserver_ids(1) as ids:
                    doc = extraire_document(file, args.type, categories, document_id=ids[0])
                    output_path = OUTPUT_DIR / f"{doc.document_id}.json"
                    ecrire_json_atomique(output_path, doc.model_dump(mode="json"))
        except Exception as e:
            print(f"  ! failed: {file.name}: {e}", file=sys.stderr)
            continue

        print(f"  -> {output_path}")
    if args.dry_run:
        print(json.dumps(dry_run_results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
