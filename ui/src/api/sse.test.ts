import { describe, expect, it } from "vitest";

import { sse, streamResponse } from "../test/fixtures";
import { SseParser, readAgentEvents, toAgentEvent } from "./sse";
import type { AgentEvent } from "./types";

describe("SseParser", () => {
  it("parses one event per blank-line-terminated block", () => {
    const parser = new SseParser();

    const messages = parser.push('event: token\ndata: {"text":"hi"}\n\n');

    expect(messages).toEqual([{ event: "token", data: '{"text":"hi"}' }]);
  });

  it("reassembles events split at arbitrary points across chunks", () => {
    const parser = new SseParser();
    const raw = 'event: token\ndata: {"text":"hello"}\n\nevent: done\ndata: {"traceId":null}\n\n';
    const messages = [];
    for (const char of raw) messages.push(...parser.push(char));

    expect(messages.map((m) => m.event)).toEqual(["token", "done"]);
  });

  it("returns several events from a single chunk", () => {
    const parser = new SseParser();

    const messages = parser.push(sse("token", { text: "a" }) + sse("token", { text: "b" }));

    expect(messages).toHaveLength(2);
  });

  it("handles CRLF line endings even when split between chunks", () => {
    const parser = new SseParser();

    const first = parser.push("event: token\r\ndata: {}\r");
    const second = parser.push("\n\r\n");

    expect(first).toEqual([]);
    expect(second).toEqual([{ event: "token", data: "{}" }]);
  });

  it("joins multi-line data, skips comments and defaults the event name", () => {
    const parser = new SseParser();

    const messages = parser.push(": keep-alive\ndata: line1\ndata: line2\n\n");

    expect(messages).toEqual([{ event: "message", data: "line1\nline2" }]);
  });

  it("flushes a final event that has no trailing blank line", () => {
    const parser = new SseParser();
    parser.push("event: done\ndata: {}");

    expect(parser.flush()).toEqual([{ event: "done", data: "{}" }]);
  });
});

describe("toAgentEvent", () => {
  it.each<[string, unknown, AgentEvent]>([
    ["token", { text: "x" }, { type: "token", text: "x" }],
    [
      "tool_start",
      { id: "t1", name: "edit_image", args: { file_id: "f1" } },
      { type: "tool_start", id: "t1", name: "edit_image", args: { file_id: "f1" } },
    ],
    [
      "tool_end",
      { id: "t1", name: "edit_image", ok: true, summary: "Saved v2" },
      { type: "tool_end", id: "t1", name: "edit_image", ok: true, summary: "Saved v2" },
    ],
    ["error", { detail: "boom" }, { type: "error", detail: "boom" }],
    ["done", { traceId: "abc" }, { type: "done", traceId: "abc" }],
    ["done", {}, { type: "done", traceId: null }],
  ])("maps %s", (event, data, expected) => {
    expect(toAgentEvent({ event, data: JSON.stringify(data) })).toEqual(expected);
  });

  it.each([
    ["unknown events", "heartbeat", "{}"],
    ["invalid JSON", "token", "{nope"],
    ["missing fields", "tool_end", '{"id":"t1"}'],
    ["malformed files", "file_version", '{"file":{"id":1}}'],
  ])("ignores %s", (_label, event, data) => {
    expect(toAgentEvent({ event, data })).toBeNull();
  });
});

describe("readAgentEvents", () => {
  it("yields typed events from a chunked byte stream", async () => {
    const body = streamResponse([
      'event: token\ndata: {"te',
      'xt":"Hel"}\n\nevent: token\ndata: {"text":"lo"}\n\nevent: ping\ndata: {}\n\n',
      sse("done", { traceId: "t" }),
    ]).body;
    if (!body) throw new Error("no body");

    const events: AgentEvent[] = [];
    for await (const event of readAgentEvents(body)) events.push(event);

    expect(events).toEqual([
      { type: "token", text: "Hel" },
      { type: "token", text: "lo" },
      { type: "done", traceId: "t" },
    ]);
  });

  it("keeps multi-byte characters intact across chunk boundaries", async () => {
    const bytes = new TextEncoder().encode(sse("token", { text: "héllo ✓" }));
    const split = bytes.indexOf(0xc3) + 1; // inside the two-byte "é"
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, split));
        controller.enqueue(bytes.slice(split));
        controller.close();
      },
    });

    const events: AgentEvent[] = [];
    for await (const event of readAgentEvents(body)) events.push(event);

    expect(events).toEqual([{ type: "token", text: "héllo ✓" }]);
  });
});
