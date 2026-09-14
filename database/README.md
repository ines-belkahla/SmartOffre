# Database

Alembic is the source of truth for the Oracle schema. The connection
URL and name map are read from `backend/.env`. Run migrations from `backend/`:

```powershell
Set-Location backend
..\vstage\Scripts\python.exe -m alembic -c alembic.ini upgrade head
Set-Location ..
```

## Oracle name map

The project uses three-letter table names for Oracle compatibility.
Copy the example and ask DBA to validate:

```powershell
copy database\oracle_name_map.example.json database\oracle_name_map.json
```

Set these in `backend/.env`:

```dotenv
OFFER_APP_DATABASE_NAME_MAP=../database/oracle_name_map.json
OFFER_APP_REQUIRE_THREE_CHARACTER_TABLES=true
```

## Import corpus

Import the existing JSON knowledge corpus after the schema exists:

```powershell
.\vstage\Scripts\python.exe scripts\import_legacy_corpus.py
```

The importer validates all files first and upserts on `legacy_document_id`, so
it is safe to run repeatedly. Historical documents are kept in
`knowledge_documents`; new user work is stored in the workflow tables.

## Generate Oracle DDL

To generate DDL scripts for DBA review:

```powershell
.\vstage\Scripts\python.exe -m offer_api.scripts.compile_oracle_ddl
```

All offers are persisted from draft creation. Approval and rejection are
workflow states, not the point at which data first enters the database.
