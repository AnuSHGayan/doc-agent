# Document Agent UI

React + TypeScript (Vite) front end for the document agent.

```bash
npm install
npm run dev          # http://localhost:5173 (expects the agent on http://localhost:8000)
npm run lint
npm run typecheck
npm test -- --run
npm run build
```

Runtime config is read from `/config.json` (`public/config.json` in development). In Docker it
is generated from `AGENT_API_URL`, `OTEL_COLLECTOR_URL` and `TRACE_UI_URL`; see `.env.example`.

```bash
docker build -t doc-agent-ui .
docker run --rm -p 3000:3000 -e AGENT_API_URL=http://localhost:8000 doc-agent-ui
```

The agent must allow the UI's origin in `CORS_ALLOWED_ORIGINS`. Browser tracing is off by default;
if you set `OTEL_COLLECTOR_URL`, that collector must allow the UI's origin in its CORS settings.
