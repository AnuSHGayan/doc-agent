import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { createApiClient } from "../api/client";
import type { StoredFile } from "../api/types";
import { jsonResponse, makeFile, mockFetch, sse, streamResponse } from "../test/fixtures";
import { INITIAL_CHAT_STATE, chatReducer, newMessage, useChatStream } from "./useChatStream";

const BASE = "http://agent.test";

function setup(chunks: string[] | (() => Response), history: unknown[] = []) {
  const onFileVersion = vi.fn<(file: StoredFile) => void>();
  const fetchFn = mockFetch({
    "GET /api/v1/sessions/s1/messages": () => jsonResponse(history),
    "POST /api/v1/sessions/s1/messages": () =>
      typeof chunks === "function" ? chunks() : streamResponse(chunks),
  });
  const api = createApiClient(BASE, fetchFn);
  const hook = renderHook(() => useChatStream(api, "s1", onFileVersion));
  return { ...hook, onFileVersion, fetchFn };
}

describe("chatReducer", () => {
  it("marks tools still running as failed when a turn ends early", () => {
    const user = newMessage("user", "hi");
    const assistant = newMessage("assistant", "", true);
    let state = chatReducer(INITIAL_CHAT_STATE, { type: "sent", user, assistant });
    state = chatReducer(state, {
      type: "event",
      assistantId: assistant.id,
      event: { type: "tool_start", id: "t1", name: "edit_image", args: {} },
    });

    state = chatReducer(state, { type: "finished", assistantId: assistant.id, stopped: true });

    expect(state.streaming).toBe(false);
    expect(state.messages[1]?.tools).toEqual([
      { id: "t1", name: "edit_image", status: "failed", summary: "Stopped" },
    ]);
    expect(state.messages[1]?.pending).toBe(false);
  });

  it("does not mutate the previous state", () => {
    const user = newMessage("user", "hi");
    const assistant = newMessage("assistant", "", true);
    const before = chatReducer(INITIAL_CHAT_STATE, { type: "sent", user, assistant });
    const snapshot = structuredClone(before);

    chatReducer(before, {
      type: "event",
      assistantId: assistant.id,
      event: { type: "token", text: "x" },
    });

    expect(before).toEqual(snapshot);
  });
});

describe("useChatStream", () => {
  it("loads history for the session", async () => {
    const { result } = setup([], [{ id: "m1", role: "user", text: "earlier" }]);

    await waitFor(() => {
      expect(result.current.messages).toHaveLength(1);
    });
    expect(result.current.messages[0]).toMatchObject({ id: "m1", role: "user", text: "earlier" });
  });

  it("streams tokens, tool activity, new file versions and the trace id", async () => {
    const edited = makeFile({ latestVersion: 2 });
    const { result, onFileVersion } = setup([
      sse("tool_start", { id: "t1", name: "edit_image", args: { file_id: "f1" } }),
      sse("tool_end", { id: "t1", name: "edit_image", ok: true, summary: "Saved version 2" }),
      sse("file_version", { file: edited }),
      sse("token", { text: "Done — " }),
      sse("token", { text: "the background is blue." }),
      sse("done", { traceId: "trace-1" }),
    ]);
    await waitFor(() => {
      expect(result.current.historyError).toBeNull();
    });

    await act(() => result.current.send("  make it blue  "));

    const [user, assistant] = result.current.messages;
    expect(user).toMatchObject({ role: "user", text: "make it blue" });
    expect(assistant).toMatchObject({
      role: "assistant",
      text: "Done — the background is blue.",
      traceId: "trace-1",
      error: null,
      pending: false,
      tools: [{ id: "t1", name: "edit_image", status: "ok", summary: "Saved version 2" }],
    });
    expect(onFileVersion).toHaveBeenCalledWith(edited);
    expect(result.current.streaming).toBe(false);
  });

  it("shows an error event from the agent", async () => {
    const { result } = setup([
      sse("token", { text: "Partial" }),
      sse("error", { detail: "Model unavailable" }),
    ]);

    await act(() => result.current.send("hi"));

    expect(result.current.messages[1]).toMatchObject({
      text: "Partial",
      error: "Model unavailable",
      pending: false,
    });
  });

  it("shows the server's detail when the request is rejected", async () => {
    const { result } = setup(() => jsonResponse({ detail: "A reply is already in progress" }, 409));

    await act(() => result.current.send("hi"));

    expect(result.current.messages[1]?.error).toBe("A reply is already in progress");
    expect(result.current.streaming).toBe(false);
  });

  it("ignores blank messages", async () => {
    const { result, fetchFn } = setup([]);

    await act(() => result.current.send("   "));

    expect(result.current.messages).toEqual([]);
    expect(fetchFn).not.toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ method: "POST" }));
  });

  it("stop() aborts the stream without reporting an error", async () => {
    let release: () => void = () => undefined;
    const { result } = setup(
      () =>
        new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              controller.enqueue(new TextEncoder().encode(sse("token", { text: "Working" })));
              release = () => {
                controller.error(new DOMException("aborted", "AbortError"));
              };
            },
          }),
        ),
    );

    let sending: Promise<void> = Promise.resolve();
    act(() => {
      sending = result.current.send("long task");
    });
    await waitFor(() => {
      expect(result.current.messages[1]?.text).toBe("Working");
    });
    expect(result.current.streaming).toBe(true);

    act(() => {
      result.current.stop();
    });
    release();
    await act(() => sending);

    expect(result.current.streaming).toBe(false);
    expect(result.current.messages[1]?.error).toBeNull();
  });
});
