/** Server-sent events: an incremental parser plus mapping to typed agent events. */

import type { AgentEvent, StoredFile } from "./types";

export interface SseMessage {
  event: string;
  data: string;
}

/**
 * Incremental SSE parser (https://html.spec.whatwg.org/multipage/server-sent-events.html).
 * Feed it text chunks of any size; it returns each message once its terminating blank line
 * has arrived.
 */
export class SseParser {
  private buffer = "";
  private eventName = "";
  private dataLines: string[] = [];

  push(chunk: string): SseMessage[] {
    this.buffer += chunk;
    const messages: SseMessage[] = [];
    let newline = this.nextLineBreak();
    while (newline !== null) {
      const line = this.buffer.slice(0, newline.index);
      this.buffer = this.buffer.slice(newline.index + newline.length);
      const message = this.processLine(line);
      if (message) messages.push(message);
      newline = this.nextLineBreak();
    }
    return messages;
  }

  /** Dispatch a final message if the stream ended without a trailing blank line. */
  flush(): SseMessage[] {
    const pending = this.buffer;
    this.buffer = "";
    const messages: SseMessage[] = [];
    if (pending) {
      const message = this.processLine(pending);
      if (message) messages.push(message);
    }
    const last = this.processLine("");
    if (last) messages.push(last);
    return messages;
  }

  private nextLineBreak(): { index: number; length: number } | null {
    const match = /\r\n|\r|\n/.exec(this.buffer);
    if (!match) return null;
    // A lone "\r" at the end may be the first half of "\r\n": wait for more input.
    if (match[0] === "\r" && match.index === this.buffer.length - 1) return null;
    return { index: match.index, length: match[0].length };
  }

  private processLine(line: string): SseMessage | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.eventName = value;
    else if (field === "data") this.dataLines.push(value);
    return null;
  }

  private dispatch(): SseMessage | null {
    if (this.dataLines.length === 0) {
      this.eventName = "";
      return null;
    }
    const message = { event: this.eventName || "message", data: this.dataLines.join("\n") };
    this.eventName = "";
    this.dataLines = [];
    return message;
  }
}

type JsonObject = Record<string, unknown>;

function isObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(obj: JsonObject, key: string): string | null {
  const value = obj[key];
  return typeof value === "string" ? value : null;
}

function isStoredFile(value: unknown): value is StoredFile {
  return (
    isObject(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.latestVersion === "number" &&
    Array.isArray(value.versions)
  );
}

/** Map one SSE message to a typed agent event. Unknown or malformed events return `null`. */
export function toAgentEvent(message: SseMessage): AgentEvent | null {
  let payload: unknown;
  try {
    payload = JSON.parse(message.data);
  } catch {
    console.warn(`Ignoring SSE event "${message.event}" with invalid JSON`);
    return null;
  }
  if (!isObject(payload)) return null;

  switch (message.event) {
    case "token": {
      const text = str(payload, "text");
      return text === null ? null : { type: "token", text };
    }
    case "tool_start": {
      const id = str(payload, "id");
      const name = str(payload, "name");
      if (id === null || name === null) return null;
      const args = isObject(payload.args) ? payload.args : {};
      return { type: "tool_start", id, name, args };
    }
    case "tool_end": {
      const id = str(payload, "id");
      const name = str(payload, "name");
      if (id === null || name === null || typeof payload.ok !== "boolean") return null;
      return { type: "tool_end", id, name, ok: payload.ok, summary: str(payload, "summary") ?? "" };
    }
    case "file_version":
      return isStoredFile(payload.file) ? { type: "file_version", file: payload.file } : null;
    case "error":
      return { type: "error", detail: str(payload, "detail") ?? "The agent reported an error." };
    case "done":
      return { type: "done", traceId: str(payload, "traceId") };
    default:
      return null;
  }
}

function* toAgentEvents(messages: SseMessage[]): Generator<AgentEvent> {
  for (const message of messages) {
    const event = toAgentEvent(message);
    if (event) yield event;
  }
}

/** Read a streamed response body as agent events. */
export async function* readAgentEvents(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<AgentEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  let finished = false;
  try {
    while (!finished) {
      const { done, value } = await reader.read();
      finished = done;
      // `stream: true` keeps multi-byte characters split across chunks intact.
      const messages = done
        ? parser.push(decoder.decode()).concat(parser.flush())
        : parser.push(decoder.decode(value, { stream: true }));
      yield* toAgentEvents(messages);
    }
  } finally {
    if (!finished) {
      // The consumer stopped early: release the network stream.
      reader.cancel().catch((error: unknown) => {
        console.warn("Failed to cancel event stream", error);
      });
    }
    reader.releaseLock();
  }
}
