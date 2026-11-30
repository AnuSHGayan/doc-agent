"""Tracing. Export is owned by amp-instrumentation (WSO2 Agent Manager); this module adds app spans.

When ``AMP_OTEL_ENDPOINT`` and ``AMP_AGENT_API_KEY`` are set, ``docker-entrypoint.sh`` starts the
agent with amp-instrumentation's bootstrap loaded (what ``amp-instrument`` does). Before any app
code runs it installs the global tracer provider, exports to Agent Manager, and traces LangChain,
OpenAI and SQLAlchemy calls (Traceloop). Without it there is no provider, and every span here is a
no-op.

On top of that, the app records:
- an HTTP server span per API request (FastAPI instrumentation; ``/healthz`` excluded), which also
  continues a trace started by the browser (``traceparent``);
- manual spans for actions the instrumentation cannot see (``agent.turn``, ``file.*``,
  ``storage.*``), via :func:`tracer`.

``AMP_TRACE_CONTENT=false`` keeps prompts, model output and tool payloads out of the traces; the
app's own spans never carry content.
"""

import logging
import os

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

_INSTRUMENTATION_NAME = "doc_agent"
_EXCLUDED_URLS = "healthz"
AMP_ENDPOINT_ENV = "AMP_OTEL_ENDPOINT"
AMP_API_KEY_ENV = "AMP_AGENT_API_KEY"

logger = logging.getLogger(__name__)


def tracer() -> trace.Tracer:
    """Tracer for manual spans; a no-op until a tracer provider is installed."""
    return trace.get_tracer(_INSTRUMENTATION_NAME)


def agent_manager_configured() -> bool:
    """Whether both Agent Manager tracing variables are set, so amp-instrumentation can export."""
    return all(os.environ.get(name, "").strip() for name in (AMP_ENDPOINT_ENV, AMP_API_KEY_ENV))


def instrument_app(app: FastAPI) -> None:
    """Add HTTP server spans to ``app``. Call before it starts serving (it adds ASGI middleware)."""
    FastAPIInstrumentor.instrument_app(
        app,
        excluded_urls=_EXCLUDED_URLS,
        exclude_spans=["receive", "send"],  # per-chunk ASGI spans add noise, not insight
    )
    if agent_manager_configured():
        logger.info("Tracing: exporting to WSO2 Agent Manager through amp-instrumentation")
    else:
        logger.info("Tracing off: set %s and %s to export", AMP_ENDPOINT_ENV, AMP_API_KEY_ENV)


def current_trace_id() -> str | None:
    """Hex trace ID of the active span, or ``None`` when there is no recording span."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    return format(context.trace_id, "032x")
