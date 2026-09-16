# Quick Start

Step-by-step guide to deploy and run the project with Jenkins and Oracle.

## Prerequisites

| Tool | Version | Check | Notes |
|------|---------|-------|-------|
| Python | 3.12+ | `python --version` | Virtual environment |
| Node.js | 20+ | `node --version` | Frontend React/Vite |
| Docker Desktop | Latest | `docker --version` | Services container |
| LibreOffice | 7.0+ | `soffice --version` | Required for DOCX-to-PDF conversion |
| Oracle Database | 19c+ | Ask DBA for connection details | Production target (3-letter tables) |
| PostgreSQL | 15+ | `psql --version` | Local development alternative |
| Jenkins | Latest | Ask DevOps for access | CI/CD deployment target |

## 1. Clone and configure

```bash
git clone <repo-url>
cd extraction_simple
copy .env.example .env
copy backend\.env.example backend\.env
copy frontend\.env.example frontend\.env
copy docker\.env.example docker\.env
```

### Edit `backend/.env`

```dotenv
OFFER_APP_ENVIRONMENT=production
OFFER_APP_DATABASE_URL=oracle+oracledb://user:password@oracle-host:1521/?service_name=YOUR_SERVICE
OFFER_APP_DATABASE_NAME_MAP=../database/oracle_name_map.json
OFFER_APP_REQUIRE_THREE_CHARACTER_TABLES=true
OFFER_APP_JWT_SECRET_KEY=<generate: python -c "import secrets; print(secrets.token_urlsafe(48))">
OFFER_APP_CORS_ORIGINS=["https://your-server-domain.com"]
OFFER_APP_OLLAMA_URL=http://ollama:11434
OFFER_APP_REDIS_URL=redis://:changeme@redis:6379/0
```

### Edit `docker/.env`

```dotenv
REDIS_PASSWORD=<choose-a-strong-password>
OLLAMA_PORT=11434
```

### Edit `frontend/.env`

```dotenv
VITE_API_URL=https://your-server-domain.com/api/v1
```

### Create Oracle name map

Copy the example and ask DBA to validate the three-letter table names:

```bash
copy database\oracle_name_map.example.json database\oracle_name_map.json
```

The file maps logical names to three-letter Oracle identifiers:

| Logical | Oracle |
|---------|--------|
| users | USR |
| demands | DMD |
| offers | OFR |
| offer_revisions | ORV |
| offer_documents | ODC |
| reviews | RVW |
| generation_runs | GRN |
| incidents | INC |
| knowledge_documents | KND |

## 2. Start all services (Ollama + Redis)

```bash
docker compose -f docker\compose.yml up -d
```

Verify all services are running:

```bash
docker compose -f docker\compose.yml ps
```

## 3. Install Python dependencies

```bash
python -m venv vstage
vstage\Scripts\activate
pip install -e ".[dev,oracle]"
```

The `[oracle]` extra installs `oracledb` for Oracle connectivity.

## 4. Pull Ollama models

Wait for Ollama to be ready (check with `docker compose logs ollama`), then pull models:

```bash
docker compose -f docker\compose.yml exec ollama ollama pull qwen2.5:7b
docker compose -f docker\compose.yml exec ollama ollama pull qwen2.5vl:7b
docker compose -f docker\compose.yml exec ollama ollama pull qwen3-embedding:0.6b
```

## 5. Initialize Oracle database

```bash
python -m alembic -c backend\alembic.ini upgrade head
python scripts\import_legacy_corpus.py
python -m offer_api.scripts.seed_users --password "YourSecurePassword!" --reset-passwords
```

Alembic will use the Oracle name map to create tables with three-letter names.

## 6. Start the application

**Terminal 1 — API:**

```bash
vstage\Scripts\activate
python -m uvicorn offer_api.main:app --host 0.0.0.0 --port 8000
```

**Terminal 2 — Frontend (dev):**

```bash
cd frontend
npm install
npm run dev
```

For production, build and serve with a reverse proxy:

```bash
cd frontend
npm install
npm run build
```

## 7. Jenkins CI/CD

### Jenkinsfile

Create a `Jenkinsfile` at the repo root for automated deployment:

```groovy
pipeline {
    agent any

    environment {
        VENV = "${WORKSPACE}/vstage"
    }

    stages {
        stage('Setup') {
            steps {
                sh 'python -m venv ${VENV}'
                sh '${VENV}/bin/pip install -e ".[dev,oracle]"'
            }
        }

        stage('Test') {
            steps {
                sh '${VENV}/bin/python -m pytest -q'
            }
        }

        stage('Build Frontend') {
            steps {
                dir('frontend') {
                    sh 'npm install'
                    sh 'npm run build'
                }
            }
        }

        stage('Deploy') {
            steps {
                sh 'cp -r frontend/dist /var/www/smartoffre/'
                sh 'sudo systemctl restart smartoffre-api'
            }
        }
    }
}
```

### Jenkins pipeline setup

1. Create a new Pipeline job in Jenkins
2. Point it to the Git repository
3. Set the branch to build (e.g., `main`)
4. Use the `Jenkinsfile` from the repo root
5. Configure credentials for Oracle and deployment targets

## 8. Reverse proxy (production)

Configure nginx or Caddy to:

1. Serve the frontend from `frontend/dist/`
2. Proxy `/api/` to `http://localhost:8000`
3. Handle HTTPS with your domain certificate

### nginx example

```nginx
server {
    listen 443 ssl;
    server_name your-server-domain.com;

    ssl_certificate /path/to/cert.pem;
    ssl_certificate_key /path/to/key.pem;

    root /path/to/extraction_simple/frontend/dist;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 25M;
    }
}
```

## Common issues

| Problem | Fix |
|---------|-----|
| `oracledb` connection error | Check Oracle host, port, service_name with DBA |
| `ORA-00942: table or view does not exist` | Run: `python -m alembic -c backend\alembic.ini upgrade head` |
| `ORA-01017: invalid username/password` | Verify credentials in `backend/.env` |
| `ModuleNotFoundError: oracledb` | Install with: `pip install -e ".[oracle]"` |
| `Three character table name validation failed` | Update `database/oracle_name_map.json` with DBA-approved names |
| `ollama` connection error | Start Ollama or check `OFFER_APP_OLLAMA_URL` |
| CORS error in browser | Make sure `OFFER_APP_CORS_ORIGINS` matches your frontend URL |
| `Production JWT secret must be non-default` | Generate a real secret |

## Project structure

```
.env.example              environment templates (copy to .env)
ai/                       AI pipeline (extraction, generation, exports)
backend/                  FastAPI API and workflow
frontend/                 React UI
database/                 Alembic migrations + Oracle name map
docker/                   Docker Compose (Redis)
data/processed/           seed corpus (22 documents)
data/reference/           effort/skills catalogues (CSV)
scripts/                  import and maintenance tools
test/                     AI pipeline tests
Jenkinsfile               CI/CD pipeline definition
```

## Useful commands

```bash
# Run all tests
python -m pytest -q

# Re-import corpus (safe to run multiple times)
python scripts\import_legacy_corpus.py

# Reset user passwords
python -m offer_api.scripts.seed_users --password "NewPassword!" --reset-passwords

# Check database migrations
python -m alembic -c backend\alembic.ini current

# Generate Oracle DDL for DBA review
python -m offer_api.scripts.compile_oracle_ddl

# Stop Docker services
docker compose -f docker\compose.yml down
```
