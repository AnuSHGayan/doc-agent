# Document Agent image, built for AKS.
#
# Uses only classic-builder Dockerfile syntax (no BuildKit-only flags such as COPY --chmod),
# because the CI builder runs without BuildKit.
#
#   docker build --target runtime -t doc-agent .
#   docker build --target dev     -t doc-agent-dev .   # lint, type-check, tests

FROM python:3.12.16-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# Shared libraries the SQL Server driver (mssql-python) loads at run time.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libltdl7 libkrb5-3 libgssapi-krb5-2 \
 && rm -rf /var/lib/apt/lists/*

# Dev image: used to run lint, type-check and tests with the source mounted at /app.
FROM base AS dev
COPY pyproject.toml ./
COPY src ./src
RUN pip install -e ".[dev]"

# Build stage: everything goes into /opt/venv, which the runtime stage copies whole.
FROM base AS build
# AKS mounts a ConfigMap volume at /usr/local/bin with no subPath, which hides everything pip
# would put there on a system Python image (uvicorn included). A venv elsewhere avoids that;
# --copies makes its python a real file rather than a symlink into /usr/local/bin.
RUN python -m venv --copies /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
# Dependencies first, from pyproject.toml alone, so this layer is reused until they change.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > requirements.txt \
 && pip install -r requirements.txt
COPY src ./src
RUN pip install --no-deps .

FROM base AS runtime
COPY --from=build /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
# /app/data is only for the SQLite fallback used when DATABASE_URL is unset (local runs). With
# SQL Server the container writes nothing to disk.
RUN useradd --create-home --uid 10001 agent \
 && mkdir -p /app/data \
 && chown 10001:10001 /app/data
COPY docker-entrypoint.sh ./
RUN chmod 0755 docker-entrypoint.sh
# Numeric user, so Kubernetes can verify runAsNonRoot without a passwd lookup.
USER 10001:10001
# The listening port; override SERVER_PORT at run time (the app reads it, default 8080).
ENV SERVER_PORT=8080
EXPOSE 8080
# Tracing to WSO2 Agent Manager turns on when AMP_OTEL_ENDPOINT and AMP_AGENT_API_KEY are set at
# run time (Agent Manager injects both); AMP_TRACE_CONTENT=false keeps prompts out of traces.
# A flat CMD with no nested "sh -c": the AKS Vault-injection wrapper prefixes the container
# command with its own script and breaks on a nested shell (see docker-entrypoint.sh).
CMD ["/app/docker-entrypoint.sh"]
