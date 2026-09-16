from __future__ import annotations

import argparse
from pathlib import Path

from sqlalchemy.dialects import oracle
from sqlalchemy.schema import CreateIndex, CreateTable

from offer_api.db.naming import configure_name_map, load_name_map


def compile_ddl(mapping_path: Path, require_three: bool = False) -> str:
    load_name_map(mapping_path, require_three)
    configure_name_map(mapping_path, require_three)
    from offer_api.db import models  # noqa: F401 - registers metadata after mapping
    from offer_api.db.base import Base

    dialect = oracle.dialect(max_identifier_length=30)
    statements: list[str] = []
    generated_names: set[str] = set()
    for table in Base.metadata.sorted_tables:
        for item in (*table.constraints, *table.indexes):
            if item.name and len(item.name) > 30:
                raise ValueError(f"Generated Oracle identifier exceeds 30 characters: {item.name}")
            if item.name and item.name.upper() in generated_names:
                raise ValueError(f"Duplicate generated Oracle identifier: {item.name}")
            if item.name:
                generated_names.add(item.name.upper())
        statements.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";")
        statements.extend(
            str(CreateIndex(index).compile(dialect=dialect)).strip() + ";"
            for index in sorted(table.indexes, key=lambda item: item.name or "")
        )
    return "\n\n".join(statements) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile mapped Oracle DDL without connecting")
    default_mapping = (
        Path("database/oracle_name_map.json")
        if Path("database/oracle_name_map.json").exists()
        else Path("database/oracle_name_map.example.json")
    )
    parser.add_argument("mapping", type=Path, nargs="?", default=default_mapping, help="Path to mapping JSON")
    parser.add_argument("--require-three-character-tables", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    ddl = compile_ddl(args.mapping, args.require_three_character_tables)
    if args.output:
        args.output.write_text(ddl, encoding="utf-8")
        print(f"Wrote Oracle DDL to {args.output}")
    else:
        print(ddl, end="")


if __name__ == "__main__":
    main()
