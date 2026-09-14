"""
Loads the company's own historical effort-estimation table (jours-homme
per type of technical work item) from a CSV file, so generation can
ground jours-homme in real historical data instead of general knowledge
alone.

Expected columns (French headers, matching the original spreadsheet):
N°, Categorie, Objet, Description, Nb estime, Duree estimee, Nb reel,
Duree reelle. Every column besides N°/Categorie/Objet is optional and
simply becomes None when blank -- the sheet is still being filled in.

NOTE: "Categorie" here (type of technical work item: operation, etat,
upload, objet db...) is a DIFFERENT axis from the project's `categorie`
field on Document (demande_service, offre_financiere...). Same word,
different meaning -- kept in this separate file on purpose.

Design note for the planned move to Postgres later: `load_effort_reference()`
returns plain dataclasses, not anything CSV-specific -- swapping this
function's body for a SQL query later is a self-contained change;
nothing else in the project needs to know where the rows came from.
"""
import csv
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .paths import REFERENCE_DIR

EFFORT_CSV_PATH = REFERENCE_DIR / "effort_jour_homme.csv"
PROFILES_CSV_PATH = REFERENCE_DIR / "profiles.csv"
RESOURCE_ALIASES_CSV_PATH = REFERENCE_DIR / "resource_aliases.csv"
CSV_DELIMITER = ","  # change to ";" if your CSV was exported by French Excel


@dataclass
class EffortRow:
    numero: str
    categorie: str
    objet: str
    description: Optional[str]
    nb_estime: Optional[float]
    duree_estimee: Optional[float]
    nb_reel: Optional[float]
    duree_reelle: Optional[float]

    @property
    def duree_par_unite(self) -> Optional[float]:
        """Prefers the REAL observed duration over the estimate, once
        enough real data exists -- actuals are ground truth, estimates
        are not. Falls back to the estimate while `duree_reelle` is
        still blank, which is the common case right now."""
        return self.duree_reelle if self.duree_reelle is not None else self.duree_estimee

    @property
    def forfait_fixe(self) -> bool:
        return self.categorie.casefold() == "forfaits"


@dataclass(frozen=True)
class ProfileRow:
    code: str
    name: str
    description: str
    applicable_resource_categories: tuple[str, ...]
    default_for_commercial: bool
    active: bool


@dataclass(frozen=True)
class ResourceAlias:
    historical_label: str
    resource_code: str
    canonical_label: str


def _to_float_or_none(value: str) -> Optional[float]:
    value = (value or "").strip().replace(",", ".")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _normalize_header(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(value.strip().lower().split())


@lru_cache(maxsize=8)
def _load_effort_reference(path_value: str, modified_ns: int) -> tuple[EffortRow, ...]:
    path = Path(path_value)
    if not path.exists():
        return ()
    with path.open(encoding="utf-8-sig", newline="") as f:
        raw_rows = list(csv.reader(f, delimiter=CSV_DELIMITER))
        header_index = next(
            (
                index
                for index, row in enumerate(raw_rows)
                if row and _normalize_header(row[0]) in {"n", "n°"}
            ),
            None,
        )
        if header_index is None:
            return []
        headers = [_normalize_header(value) for value in raw_rows[header_index]]
        rows = []
        for values in raw_rows[header_index + 1:]:
            row = dict(zip(headers, values))
            categorie = (row.get("categorie") or "").strip()
            objet = (row.get("objet") or "").strip()
            if not categorie and not objet:
                continue  # skip genuinely empty rows
            rows.append(EffortRow(
                numero=(row.get("n°") or row.get("n") or "").strip(),
                categorie=categorie,
                objet=objet,
                description=(row.get("description") or "").strip() or None,
                nb_estime=_to_float_or_none(
                    row.get("nombre estime") or row.get("nb estime") or ""
                ),
                duree_estimee=_to_float_or_none(row.get("duree estimee") or ""),
                nb_reel=_to_float_or_none(
                    row.get("nombre reel") or row.get("nb reel") or ""
                ),
                duree_reelle=_to_float_or_none(row.get("duree reelle") or ""),
            ))
        return tuple(rows)


def load_effort_reference(path: Path = EFFORT_CSV_PATH) -> list[EffortRow]:
    """Load the reference once per file revision."""
    resolved = path.resolve()
    modified_ns = resolved.stat().st_mtime_ns if resolved.exists() else 0
    return list(_load_effort_reference(str(resolved), modified_ns))


def _is_true(value: str) -> bool:
    return value.strip().casefold() in {"1", "true", "yes", "oui"}


def load_profiles(path: Path = PROFILES_CSV_PATH) -> list[ProfileRow]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = []
        for raw in csv.DictReader(file):
            categories = tuple(
                item.strip() for item in raw["applicable_resource_categories"].split(";")
                if item.strip()
            )
            rows.append(ProfileRow(
                code=raw["code"].strip(),
                name=raw["name"].strip(),
                description=raw["description"].strip(),
                applicable_resource_categories=categories,
                default_for_commercial=_is_true(raw["default_for_commercial"]),
                active=_is_true(raw["active"]),
            ))
    if len({row.code for row in rows}) != len(rows):
        raise ValueError("Profile codes must be unique")
    if sum(row.default_for_commercial and row.active for row in rows) != 1:
        raise ValueError("Exactly one active commercial-default profile is required")
    return rows


def load_resource_aliases(path: Path = RESOURCE_ALIASES_CSV_PATH) -> list[ResourceAlias]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return [
            ResourceAlias(
                historical_label=raw["historical_label"].strip(),
                resource_code=raw["resource_code"].strip(),
                canonical_label=raw["canonical_label"].strip(),
            )
            for raw in csv.DictReader(file)
            if raw.get("historical_label") and raw.get("resource_code")
        ]
