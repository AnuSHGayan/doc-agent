"""Start the API server: ``doc-agent`` (console script) or ``python -m doc_agent``.

Settings come from the environment (and ``.env``); ``SERVER_PORT`` picks the port, default 8080.
Prefer the console script: amp-instrumentation (Traceloop) names the traced service after
``argv[0]``, so ``python -m doc_agent`` would show up as ``python``.
"""

import uvicorn

from doc_agent.config import Settings
from doc_agent.main import create_app

# Bind every interface: the server runs in a container, behind the cluster's service.
SERVER_HOST = "0.0.0.0"  # noqa: S104


def main() -> None:
    """Build the app from the environment and serve it until stopped."""
    settings = Settings()
    uvicorn.run(create_app(settings), host=SERVER_HOST, port=settings.server_port)


if __name__ == "__main__":
    main()
