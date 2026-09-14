# Backend

FastAPI service for authentication, offer workflow, review, administration,
statistics, and orchestration of the AI pipeline.

## Local commands

From the repository root:

```powershell
.\vstage\Scripts\python.exe -m pip install -e ".[dev,oracle]"
```

From the repository root:

```powershell
.\vstage\Scripts\python.exe -m uvicorn offer_api.main:app --reload `
  --reload-dir backend --reload-dir ai --reload-dir assets `
  --reload-include "*.png"
.\vstage\Scripts\python.exe -m pytest -q
```

API documentation is available at `http://127.0.0.1:8000/docs` outside
production. Health check: `GET /api/v1/health`.

## Local test users

Create or reset the three non-production accounts:

```powershell
.\vstage\Scripts\python.exe -m offer_api.scripts.seed_users `
  --password "your-secure-password" --reset-passwords
```

This command refuses to run when `OFFER_APP_ENVIRONMENT=production`.
The database URL is read from `backend/.env`.

## Database migrations

Set `OFFER_APP_DATABASE_URL`, then run from the repository root:

```powershell
.\vstage\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
.\vstage\Scripts\python.exe -m alembic -c backend\alembic.ini current
.\vstage\Scripts\python.exe -m alembic -c backend\alembic.ini check
```

Create future migrations after changing SQLAlchemy models:

```powershell
.\vstage\Scripts\python.exe -m alembic -c backend\alembic.ini revision --autogenerate -m "describe change"
```
