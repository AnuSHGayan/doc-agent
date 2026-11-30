/**
 * Browser tracing. Each user action runs inside a span (`ui.*`); fetches made through
 * `run()` inside that span are its children and carry `traceparent` to the agent, so the
 * click and the backend work appear in one trace.
 */

import {
  type Attributes,
  type Span,
  SpanStatusCode,
  context,
  propagation,
  trace,
} from "@opentelemetry/api";
import { W3CTraceContextPropagator } from "@opentelemetry/core";
import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-http";
import { registerInstrumentations } from "@opentelemetry/instrumentation";
import { FetchInstrumentation } from "@opentelemetry/instrumentation-fetch";
import { resourceFromAttributes } from "@opentelemetry/resources";
import { BatchSpanProcessor, StackContextManager, TracerProvider } from "@opentelemetry/sdk-trace";
import { ATTR_SERVICE_NAME } from "@opentelemetry/semantic-conventions";

import type { AppConfig } from "./config";

export const SERVICE_NAME = "doc-agent-ui";
const TRACER_NAME = "doc-agent-ui";

export type UiAction =
  | "ui.session.create"
  | "ui.file.upload"
  | "ui.message.send"
  | "ui.file.download"
  | "ui.file.delete"
  | "ui.version.select";

/** Runs `fn` with the action span active, so a `fetch` it starts is the span's child. */
export type RunInSpan = <T>(fn: () => T) => T;

const escapeRegExp = (value: string): string => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * Install tracing. A no-op when no collector is configured. Trace headers are only sent to the
 * agent's origin, never to third parties.
 */
export function initTelemetry(config: AppConfig): void {
  if (!config.otelCollectorUrl) return;

  const provider = new TracerProvider({
    resource: resourceFromAttributes({ [ATTR_SERVICE_NAME]: SERVICE_NAME }),
    spanProcessors: [
      new BatchSpanProcessor({
        exporter: new OTLPTraceExporter({ url: `${config.otelCollectorUrl}/v1/traces` }),
      }),
    ],
  });
  context.setGlobalContextManager(new StackContextManager().enable());
  propagation.setGlobalPropagator(new W3CTraceContextPropagator());
  trace.setGlobalTracerProvider(provider);

  const agentOrigin = new URL(config.agentApiUrl).origin;
  registerInstrumentations({
    tracerProvider: provider,
    instrumentations: [
      new FetchInstrumentation({
        propagateTraceHeaderCorsUrls: [new RegExp(`^${escapeRegExp(agentOrigin)}(/|$)`)],
        // Do not trace the exporter's own requests or the config fetch.
        ignoreUrls: [new RegExp(`^${escapeRegExp(config.otelCollectorUrl)}`), /\/config\.json$/],
      }),
    ],
  });
}

/**
 * Run a user action inside a span named `name`. The span records failures and always ends.
 * Attributes must describe the action (ids, kinds, versions) — never file or message content.
 */
export async function withSpan<T>(
  name: UiAction,
  attributes: Attributes,
  fn: (run: RunInSpan, span: Span) => Promise<T>,
): Promise<T> {
  const span = trace.getTracer(TRACER_NAME).startSpan(name, { attributes });
  const spanContext = trace.setSpan(context.active(), span);
  const run: RunInSpan = (inner) => context.with(spanContext, inner);
  try {
    return await fn(run, span);
  } catch (error) {
    span.recordException(error instanceof Error ? error : String(error));
    span.setStatus({ code: SpanStatusCode.ERROR, message: errorName(error) });
    throw error;
  } finally {
    span.end();
  }
}

/** Record an instantaneous action that makes no request of its own (e.g. a native download). */
export function recordAction(name: UiAction, attributes: Attributes): void {
  trace.getTracer(TRACER_NAME).startSpan(name, { attributes }).end();
}

function errorName(error: unknown): string {
  if (error instanceof Error) return error.name;
  return "Error";
}
