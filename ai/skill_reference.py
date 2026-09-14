from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .paths import REFERENCE_DIR


SKILLS_CSV_PATH = REFERENCE_DIR / "skills.csv"


@dataclass(frozen=True)
class SkillRow:
    code: str
    name: str
    suggested_profiles: tuple[str, ...]
    keywords: tuple[str, ...]
    active: bool


def _items(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in (value or "").split(";") if item.strip())


def _normalized(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in value if not unicodedata.combining(char)).split())


def load_skills(path: Path = SKILLS_CSV_PATH) -> list[SkillRow]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = [
            SkillRow(
                code=raw["code"].strip().upper(),
                name=raw["name"].strip(),
                suggested_profiles=tuple(item.upper() for item in _items(raw["suggested_profiles"])),
                keywords=_items(raw["keywords"]),
                active=raw["active"].strip().casefold() in {"1", "true", "yes", "oui"},
            )
            for raw in csv.DictReader(file)
        ]
    if len({row.code for row in rows}) != len(rows):
        raise ValueError("Skill codes must be unique")
    return rows


def skill_codes_for_text(value: str) -> list[str]:
    text = _normalized(value)
    return [
        skill.code
        for skill in load_skills()
        if skill.active
        and any(
            re.search(rf"(?<!\w){re.escape(_normalized(keyword))}(?!\w)", text)
            for keyword in skill.keywords
        )
    ]
