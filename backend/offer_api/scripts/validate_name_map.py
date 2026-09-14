from __future__ import annotations

import argparse
from pathlib import Path

from offer_api.db.naming import LOGICAL_SCHEMA, load_name_map


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a complete Oracle physical-name mapping")
    parser.add_argument("mapping", type=Path)
    parser.add_argument("--require-three-character-tables", action="store_true")
    args = parser.parse_args()
    mapping = load_name_map(args.mapping, args.require_three_character_tables)
    column_count = sum(len(columns) for columns in LOGICAL_SCHEMA.values())
    print(
        f"Valid mapping: {len(mapping.tables)} tables, {column_count} columns; "
        f"source={mapping.source}"
    )
    for logical, physical in mapping.tables.items():
        print(f"  {logical} -> {physical} ({len(mapping.columns[logical])} columns)")


if __name__ == "__main__":
    main()
