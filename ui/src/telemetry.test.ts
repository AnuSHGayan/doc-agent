import { SpanStatusCode, context, trace } from "@opentelemetry/api";
import {
  InMemorySpanExporter,
  SimpleSpanProcessor,
  StackContextManager,
  TracerProvider,
} from "@opentelemetry/sdk-trace";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { recordAction, withSpan } from "./telemetry";

const exporter = new InMemorySpanExporter();
const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });

/** Finished spans, after the processor has handed them to the exporter. */
async function finishedSpans() {
  await provider.forceFlush();
  return exporter.getFinishedSpans();
}

beforeAll(() => {
  context.setGlobalContextManager(new StackContextManager().enable());
  trace.setGlobalTracerProvider(provider);
});

afterAll(() => {
  trace.disable();
  context.disable();
});

beforeEach(() => {
  exporter.reset();
});

describe("withSpan", () => {
  it("makes the action span active inside run(), so fetches become its children", async () => {
    let activeInRun: string | undefined;

    await withSpan("ui.file.upload", { "file.kind": "image" }, (run, span) => {
      activeInRun = run(() => trace.getActiveSpan()?.spanContext().spanId);
      expect(activeInRun).toBe(span.spanContext().spanId);
      return Promise.resolve();
    });

    const [span] = await finishedSpans();
    expect(span?.name).toBe("ui.file.upload");
    expect(span?.attributes["file.kind"]).toBe("image");
    expect(span?.status.code).toBe(SpanStatusCode.UNSET);
  });

  it("records failures, ends the span and rethrows", async () => {
    const failure = new TypeError("network down");

    await expect(
      withSpan("ui.file.delete", {}, () => Promise.reject(failure)),
    ).rejects.toBe(failure);

    const [span] = await finishedSpans();
    expect(span?.status).toEqual({ code: SpanStatusCode.ERROR, message: "TypeError" });
    expect(span?.events.map((e) => e.name)).toContain("exception");
  });
});

describe("recordAction", () => {
  it("emits a finished span", async () => {
    recordAction("ui.file.download", { "file.version": 2 });

    const [span] = await finishedSpans();
    expect(span?.name).toBe("ui.file.download");
    expect(span?.attributes["file.version"]).toBe(2);
  });
});
