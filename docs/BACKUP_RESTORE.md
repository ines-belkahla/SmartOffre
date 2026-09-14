# PostgreSQL backup and restore

These commands use the native PostgreSQL client tools and a locally managed
database. Adjust host, port, user, and database names for the environment.

## Create a backup

```powershell
New-Item -ItemType Directory -Force backups | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$file = "backups\offer_workflow-$stamp.dump"
$env:PGPASSWORD = "replace-with-the-database-password"
pg_dump --host localhost --port 5432 --username offer_app --dbname offer_workflow --format=custom --file $file
pg_restore --list $file | Out-Null
Remove-Item Env:PGPASSWORD
```

Use PostgreSQL custom format so the archive can be inspected and selectively
restored. Do not place passwords in filenames, scripts, logs, or source control.

## Restore into a clean database

Stop application writes first. Restore to a separate database so the current
database remains available for comparison.

```powershell
$file = "backups\offer_workflow-YYYYMMDD-HHMMSS.dump"
$env:PGPASSWORD = "replace-with-the-database-password"
dropdb --host localhost --port 5432 --username offer_app --if-exists --force offer_workflow_restore
createdb --host localhost --port 5432 --username offer_app --owner offer_app offer_workflow_restore
pg_restore --host localhost --port 5432 --username offer_app --dbname offer_workflow_restore --no-owner --no-privileges $file
psql --host localhost --port 5432 --username offer_app --dbname offer_workflow_restore --command "SELECT version_num FROM alembic_version;"
Remove-Item Env:PGPASSWORD
```

Compare critical table row counts with the source database, point a temporary
backend instance at `offer_workflow_restore`, and exercise the health endpoint
and a representative read-only workflow.

## Operations policy

- Create a custom-format backup daily and alert on failures or missing files.
- Retain daily backups for 14 days, weekly backups for 8 weeks, and monthly
  backups for 12 months unless legal requirements differ.
- Encrypt backups and transfers, restrict access, and keep one encrypted copy
  outside the application machine.
- Back up `data/raw/` and other retained source artifacts separately. The
  database contains extracted knowledge payloads and source filenames, not the
  original uploaded PDFs.
- Restore a recent backup into an isolated database every quarter and record
  the verification result.
