# Docker infrastructure

Ollama (AI models) and Redis are isolated from the application source.

After Docker Desktop is running:

```powershell
Copy-Item docker\.env.example docker\.env
docker compose --env-file docker\.env -f docker\compose.yml up -d
docker compose --env-file docker\.env -f docker\compose.yml ps
```

Pull the required models after Ollama starts:

```powershell
docker compose -f docker\compose.yml exec ollama ollama pull qwen2.5:7b
docker compose -f docker\compose.yml exec ollama ollama pull qwen2.5vl:7b
docker compose -f docker\compose.yml exec ollama ollama pull qwen3-embedding:0.6b
```

Do not commit `docker/.env` because it contains local credentials.

## GPU support

The Ollama service is configured to use NVIDIA GPUs by default. If no GPU is
available, remove the `deploy.resources.reservations.devices` section from
`compose.yml` and Ollama will run on CPU (slower).
