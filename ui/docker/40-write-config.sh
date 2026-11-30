#!/bin/sh
# Writes the UI's runtime config from environment variables before nginx starts.
set -eu

CONFIG=/usr/share/nginx/html/config.json

# Escape a value for a JSON string: backslashes, quotes, and drop control characters.
json_escape() {
    printf '%s' "$1" | tr -d '\000-\037' | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

AGENT_API_URL="${AGENT_API_URL:-http://localhost:8000}"
# Both optional and empty by default: browser tracing and trace links stay off unless set.
OTEL_COLLECTOR_URL="${OTEL_COLLECTOR_URL:-}"
TRACE_UI_URL="${TRACE_UI_URL:-}"

cat > "$CONFIG" <<JSON
{
  "agentApiUrl": "$(json_escape "$AGENT_API_URL")",
  "otelCollectorUrl": "$(json_escape "$OTEL_COLLECTOR_URL")",
  "traceUiUrl": "$(json_escape "$TRACE_UI_URL")"
}
JSON

echo "40-write-config.sh: wrote $CONFIG (agentApiUrl=$AGENT_API_URL)"
