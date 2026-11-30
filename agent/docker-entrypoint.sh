#!/bin/sh
# Starts the agent. A real script rather than an inline shell-form CMD: the AKS Vault-injection
# wrapper builds the container command as "<source Vault secrets>; <cmd>", and a CMD whose own
# value is "sh -c '...'" nests a second, unquoted shell inside that line and breaks it. With
# this script the image CMD (and the chart's cmd) is one flat path: /app/docker-entrypoint.sh.
#
# The port is SERVER_PORT (default 8080), read by the app's settings.
#
# Tracing (WSO2 Agent Manager): with AMP_OTEL_ENDPOINT and AMP_AGENT_API_KEY set, the agent starts
# with amp-instrumentation's sitecustomize on PYTHONPATH. That is exactly what
# `amp-instrument doc-agent` does, minus its extra parent process: amp-instrument runs the
# command as a child and does not pass SIGTERM on, and Kubernetes signals PID 1 only, so the
# agent would be killed without a graceful shutdown. Here `exec` keeps the agent as PID 1.
# Without the two variables the agent runs untraced.
set -e
if [ -n "${AMP_OTEL_ENDPOINT:-}" ] && [ -n "${AMP_AGENT_API_KEY:-}" ]; then
    AMP_BOOTSTRAP="$(python -c 'import pathlib, amp_instrumentation; print(pathlib.Path(amp_instrumentation.__file__).parent / "_bootstrap")')"
    if [ ! -f "$AMP_BOOTSTRAP/sitecustomize.py" ]; then
        echo "docker-entrypoint.sh: amp-instrumentation bootstrap not found at $AMP_BOOTSTRAP" >&2
        exit 1
    fi
    export PYTHONPATH="${AMP_BOOTSTRAP}${PYTHONPATH:+:$PYTHONPATH}"
fi
exec doc-agent
