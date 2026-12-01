# Document Agent

Upload images and documents, ask questions about them, and ask for edits that come back as new,
downloadable versions. A LangGraph agent on OpenAI models (or any OpenAI-compatible gateway),
with a separate React UI, and traces published to WSO2 Agent Manager through amp-instrumentation.

| Folder    | What it is |
|-----------|------------|
| `agent/`    | Python 3.12 FastAPI service: file API, ingest pipeline, LangGraph agent and tools; `agent/database/` holds the SQL Server schema scripts, run by hand before the agent is deployed against SQL Server |
| `ui/`       | React 19 + TypeScript web app (served by nginx in Docker) |
| `deploy/`   | Docker Compose stack: UI and agent (+ optional SQL Server) |

## Run locally

```bash
cp agent/.env.example agent/.env      # fill in LLM_BASE_URL, LLM_API_KEY, model IDs
docker compose -f deploy/docker-compose.yml up --build -d
```

| URL | What |
|---|---|
| http://localhost:3000 | Web UI |
| http://localhost:8000/docs | Agent API (OpenAPI) |

Stop with `docker compose -f deploy/docker-compose.yml down` (add `-v` to delete stored files
and chat history).

The agent stores everything in a SQLite file on the `agent-data` volume. To run against SQL
Server instead, set `MSSQL_SA_PASSWORD` and add `-f deploy/docker-compose.mssql.yml` to the
command above; it starts SQL Server and applies the schema before the agent starts.

> **Upgrading an existing local stack:** file bytes and chat history moved into the database.
> Data saved by an earlier version cannot be read; run `down -v` once before `up`.

## What the agent can do

| Tool | Does |
|---|---|
| `list_files` | Lists the chat's files, ids and versions |
| `read_document` | Reads one page of a PDF, Word, Excel, PowerPoint or text file |
| `view_image` | Shows an image to the vision model |
| `edit_image` | AI edit from an instruction, via `images.edit` on `LLM_IMAGE_MODEL` |
| `transform_image` | Resize, crop, rotate, flip, grayscale, convert format (exact, no AI) |
| `edit_docx` | Replace text; rewrite, insert or delete paragraphs |
| `edit_xlsx` | Set cells or formulas; append or delete rows; add or rename sheets |
| `edit_pptx` | Replace text; add a title-and-bullets slide |
| `edit_text` | Replace, append or rewrite txt / md / csv / json |
| `create_document` | Create a new docx / xlsx / md / txt / csv (also how PDF "edits" are delivered) |

Every edit saves a **new version**; earlier versions stay downloadable. Edits are checked like
uploads (type, safety) before they are stored. Tools only see files in their own chat.

## Configuration

**Agent** — environment variables, see [`agent/.env.example`](agent/.env.example).

The credential in `LLM_API_KEY` is sent as `<LLM_AUTH_HEADER>: <LLM_AUTH_SCHEME> <key>`:

| Gateway expects | `LLM_AUTH_HEADER` | `LLM_AUTH_SCHEME` |
|---|---|---|
| `Authorization: Bearer <key>` (OpenAI) | `Authorization` | *(unset)* or `Bearer` |
| `API-Key: <key>` (WSO2 Agent Manager LLM proxy) | `API-Key` | *(unset)* |
| `api-key: <key>` (Azure-style) | `api-key` | *(unset)* |
| `Authorization: Token <key>` | `Authorization` | `Token` |

Leave `LLM_AUTH_SCHEME` unset unless the gateway needs a prefix: unset means `Bearer` on
`Authorization` and the raw key on any other header. With a non-`Authorization` header, no
`Authorization` header is sent at all.

The endpoint must support Chat Completions with tool calling and image input, and `images.edit`
returning `b64_json` for AI image edits (e.g. `gpt-image-1`). Other features work without
`images.edit`.

For a classic Azure OpenAI endpoint (`https://<resource>.openai.azure.com/openai/deployments/<deployment>`),
set `LLM_API_VERSION` (e.g. `2024-12-01-preview`); it is sent as the `api-version` query
parameter on every request. Leave it empty for other endpoints.

Other agent settings: `AGENT_MAX_STEPS` (model calls per turn, default 8), `MAX_UPLOAD_MB`
(default 25), `CORS_ALLOWED_ORIGINS`, `SERVER_PORT` (listening port, default 8080), `LOG_LEVEL`.

**Database** — one database holds sessions, files, file bytes and chat history:

| `DATABASE_URL` | Used for | Tables |
|---|---|---|
| empty (default) | Local development: SQLite file `./data/agent.db` | Created at start-up |
| `mssql+mssqlpython://<user>@<server>:1433/doc_agent?Encrypt=yes` | AKS, with SQL Server or Azure SQL | Created beforehand from [`agent/database/`](agent/database/README.md); the agent refuses to start if one is missing |

`DATABASE_PASSWORD` supplies the password separately, so it can come from a secret store.

**UI** — runtime environment of the UI container, see [`ui/.env.example`](ui/.env.example):
`AGENT_API_URL`, and optionally `OTEL_COLLECTOR_URL` (browser traces to an OTLP collector; empty,
the default, disables them) and `TRACE_UI_URL` (empty hides trace links). These are browser-facing URLs.

## Deploy on AKS

The agent image (`agent/Dockerfile`, target `runtime`) is built for the AKS Helm chart:

| Setting | Value |
|---|---|
| Container command (`cmd:` in the chart) | `/app/docker-entrypoint.sh` — a flat path, so the Vault-injection wrapper can prefix it |
| Port | `SERVER_PORT`, default `8080`; liveness/readiness probe `GET /healthz` |
| User | uid `10001`, non-root; writes nothing to disk when `DATABASE_URL` is set |
| Python | `/opt/venv` (not `/usr/local/bin`, which the chart's ConfigMap mount hides) |
| Secrets (Vault) | `LLM_API_KEY`, `DATABASE_PASSWORD`, `AMP_AGENT_API_KEY` |
| Required env | `LLM_BASE_URL`, `LLM_CHAT_MODEL`, `LLM_IMAGE_MODEL`, `DATABASE_URL`, `CORS_ALLOWED_ORIGINS`; `LLM_API_VERSION` for Azure OpenAI |
| Tracing env | `AMP_OTEL_ENDPOINT` + `AMP_AGENT_API_KEY` (Agent Manager), optional `AMP_TRACE_CONTENT=false` |
| Replicas | 1 (see Known limitations) |

Before the first deploy, a DBA creates the database and runs `agent/database/mssql/001_create_schema.sql`
(and optionally `002_grant_app_user.sql`); see [`agent/database/README.md`](agent/database/README.md).
The image builds with or without BuildKit.

## Tracing

Traces go to **WSO2 Agent Manager** through [amp-instrumentation](https://github.com/wso2/agent-manager)
(`amp-instrumentation==0.4.1`, Traceloop-based). There is no collector in this repository.

| Variable | Set by | Effect |
|---|---|---|
| `AMP_OTEL_ENDPOINT` | Agent Manager (injected), or you | Where traces go |
| `AMP_AGENT_API_KEY` | Agent Manager (injected), or you from the console | Sent as `x-amp-api-key` |
| `AMP_TRACE_CONTENT` | you | `false` keeps prompts, model output and tool payloads out of traces (default `true`) |

With both of the first two set, `docker-entrypoint.sh` starts the agent with amp-instrumentation's
bootstrap on `PYTHONPATH`, which is what `amp-instrument doc-agent` does. It does this itself
because `amp-instrument` runs the agent as a child process and does not pass SIGTERM on, so
Kubernetes would kill the agent without a graceful shutdown. Without them the agent runs untraced.
Outside the container, run `amp-instrument doc-agent` with the same variables.

One chat turn is one trace:

```
POST /api/v1/sessions/{id}/messages     HTTP server span (FastAPI)
└─ agent.turn                           app span: session.id
   ├─ invoke_agent chat_turn            LangChain / LangGraph (Traceloop)
   │  ├─ ChatOpenAI.chat                LLM calls, with model and token usage
   │  └─ execute_tool <tool>            tool calls
   └─ file.save_version → file.detect, file.safety_check, file.extract, storage.write_version
```

Each chat reply ends with its trace ID (the `done` event), and every API response carries an
`X-Trace-Id` header, so a user report leads straight to the trace in Agent Manager. Traceloop names
the service after the console script's path (`/opt/venv/bin/doc-agent` in the image).

## Chat API

All routes are under `/api/v1`; `/healthz` is not. `POST /api/v1/sessions/{id}/messages` with
`{"text": "..."}` streams Server-Sent Events:

| Event | Data |
|---|---|
| `token` | `{text}` — a piece of the reply |
| `tool_start` | `{id, name, args}` |
| `tool_end` | `{id, name, ok, summary}` |
| `file_version` | `{file}` — the changed or created file, with all versions |
| `error` | `{detail}` |
| `done` | `{traceId}` — always last |

`GET /api/v1/sessions/{id}/messages` returns the history. A second message while a reply is
running gets `409`. File endpoints are all under `/api/v1/sessions/{id}/files`, so a file is only
reachable through the chat it belongs to: see http://localhost:8000/docs.

## Develop

**Agent** — the tracing instrumentation needs Python `< 3.15`, so checks run in a 3.12 container:

```bash
cd agent
docker build --target dev -t doc-agent-dev .
docker run --rm -v "$PWD":/app -w /app doc-agent-dev \
  sh -c "ruff format --check . && ruff check . && mypy src tests && pytest -q"
```

The suite runs on SQLite. To run it against a SQL Server too, add
`-e TEST_DATABASE_URL=mssql+mssqlpython://sa@<host>:1433/doc_agent_test?Encrypt=yes&TrustServerCertificate=yes -e TEST_DATABASE_PASSWORD=...`;
the schema scripts are applied first.

**UI** — Node 24+:

```bash
cd ui
npm install
npm run dev                      # http://localhost:5173, uses public/config.json
npm run lint && npm run typecheck && npm test -- --run && npm run build
```

## Supported files

PNG, JPEG, WebP, PDF, DOCX, XLSX, PPTX, TXT, MD, CSV, JSON, up to `MAX_UPLOAD_MB`. Types are
detected from content, not the filename. Macro-enabled or encrypted Office files, encrypted
PDFs, zip bombs and oversized images are rejected. PDFs are read-only; edits come back as a new
document.

## Security notes

- Uploaded content is sent to `LLM_BASE_URL` when the agent reads it. Point it at an approved
  endpoint before using real documents.
- Document text reaches the model inside `<document_content>` tags, and the system prompt tells
  it to treat that as data. This reduces prompt-injection risk; it does not eliminate it.
- There is no user authentication: anyone who can reach the agent API can use it. Run it on a
  trusted network or behind an authenticating gateway.
- Previews are plain text; the UI never renders document HTML.

## Known limitations

- Not in v1: in-place PDF editing, legacy `.doc`/`.xls`/`.ppt`, audio/video, semantic search
  over very large documents, virus scanning, object storage for file bytes, user accounts.
- AI image edits need an image model that returns inline `b64_json`.
- One reply at a time per chat, enforced in-process: run **one agent replica** on AKS until
  that lock moves into the database.
- In traces, file and HTTP spans of a tool appear under `agent.turn` rather than nested under
  the tool's own span (an OpenInference instrumentation limitation); nothing is missing.
