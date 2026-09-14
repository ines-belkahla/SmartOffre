# Oracle readiness

The backend ORM can target the existing PostgreSQL schema unchanged or Oracle 12c+. No final Oracle baseline is included: physical names, ownership, tablespaces, grants, and any company sequence policy must come from the DBA.

## Ready now

- One complete JSON map controls every physical table, column, and foreign-key target while Python model/API names stay stable.
- PostgreSQL keeps JSONB and native enums. Oracle stores JSON as UTF-8 JSON text in CLOB columns and stores enum values in bounded VARCHAR2 columns.
- Boolean values remain Python `bool`; Oracle uses a one-character representation.
- Identity columns compile for Oracle 12c+. Pre-12c deployments or company-managed sequences need DBA details before a baseline can be produced.
- Checks, offer filters, statistics, and the legacy importer avoid PostgreSQL-only SQL.
- Constraint/index names use deterministic hashed names no longer than 30 characters.

The current PostgreSQL Alembic revision is intentionally unchanged. Python defaults replace PostgreSQL-only JSON/boolean/status default expressions in ORM-created objects; the deployed PostgreSQL defaults from that revision remain in place.

## DBA input required

Copy `database/oracle_name_map.example.json` and replace every illustrative physical name. The example's three-character table names are examples only and are not claimed to be approved company abbreviations. The mapping must include all 10 tables and all columns. Names must be unique in Oracle scope, safe unquoted identifiers, and at most 30 characters. Only table names are required to have exactly three characters when that policy is enabled; columns such as a six-character `codclt` are valid. Mapping values are normalized to lowercase in SQLAlchemy metadata so Oracle uses ordinary unquoted, case-insensitive identifiers.

Configure and restart the process after any map change:

```dotenv
OFFER_APP_DATABASE_URL=oracle+oracledb://offer_app:password@dbhost:1521/?service_name=ORCLPDB1
OFFER_APP_DATABASE_NAME_MAP=C:/secure/config/oracle_names.json
OFFER_APP_REQUIRE_THREE_CHARACTER_TABLES=true
OFFER_APP_ORACLE_MAX_IDENTIFIER_LENGTH=30
```

An Easy Connect URL can also use `oracle+oracledb://offer_app:password@dbhost:1521/ORCLPDB1`. Confirm the exact URL/connect descriptor and Oracle client mode with the DBA. Install the optional driver with `python -m pip install -e "backend[oracle]"`.

## Offline review

Run from `backend/` after installing the backend package:

```powershell
python -m offer_api.scripts.validate_name_map ..\database\oracle_names.json --require-three-character-tables
python -m offer_api.scripts.compile_oracle_ddl ..\database\oracle_names.json --require-three-character-tables --output oracle-review.sql
```

Both commands run without a database connection. Validation fails on incomplete, extra, duplicate, unsafe, or overlength identifiers. DDL compilation also rejects generated constraint/index names longer than 30 characters.

The generated SQL is review material, not an approved baseline. A safe existing-table path is for the DBA to create the reviewed objects, then inspect reflected tables/constraints and stamp an agreed Oracle Alembic baseline. Do not blindly run the PostgreSQL initial revision or stamp before inspection.

## Import and scaling

From the repository root, with the backend installed editable so `offer_api` is importable:

```powershell
python scripts\import_legacy_corpus.py --database-url "oracle+oracledb://..."
```

The importer uses ORM sessions and updates existing rows by legacy document ID, preserving inserted/updated counts. Offer client filtering and admin statistics intentionally load the filtered MVP result set and aggregate in Python for dialect portability. This is suitable for the current small dataset; add pagination or a dialect-tested reporting layer before large-scale use.

Before production, rehearse schema creation against a disposable Oracle 12c+ instance, import a data copy, compare row counts and JSON round trips, exercise all role workflows, and run backend integration tests using the actual DBA map. No live Oracle integration is implied by offline DDL compilation.
