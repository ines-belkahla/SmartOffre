# Frontend

React and TypeScript interface for the three application actors.

```powershell
Set-Location frontend
npm install
npm run dev
```

The development app runs at `http://localhost:5173` and connects to
`http://127.0.0.1:8000/api/v1`. Override this with `VITE_API_URL` if needed.

Planned areas:

- Engineer workspace for demand input, generation, editing, and submission.
- Director review queue for approval, rejection, and change requests.
- Admin oversight for offers, quality, incidents, statistics, and AI details.

The connected slice now includes:

- a French, chat-first engineer workspace for generation and revision history;
- submission and director approval, rejection, or change requests;
- engineer offer lists and optional dashboards;
- admin PDF ingestion into PostgreSQL and the active RAG corpus;
- a collapsible desktop sidebar.

Generation and historical extraction use the local Ollama models configured by
the root `.env`. They can take longer than normal API requests and are kept
synchronous for this first MVP.
