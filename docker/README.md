# Docker infrastructure

PostgreSQL with pgvector and Redis are isolated from the application source.
Port `5433` avoids conflicting with the existing local PostgreSQL service on
port `5432`.

After Docker Desktop is running:

```powershell
Copy-Item docker\.env.example docker\.env
docker compose --env-file docker\.env -f docker\compose.yml up -d
docker compose --env-file docker\.env -f docker\compose.yml ps
```

Do not commit `docker/.env` because it contains local credentials.
