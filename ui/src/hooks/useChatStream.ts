import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import type { ApiClient } from "../api/client";
import { readAgentEvents } from "../api/sse";
import type { AgentEvent, HistoryMessage, Role, StoredFile } from "../api/types";
import { describeError } from "../format";
import { withSpan } from "../telemetry";

export interface ToolCall {
  id: string;
  name: string;
  status: "running" | "ok" | "failed";
  summary: string;
}

export interface ChatMessage {
  id: string;
  role: Role;
  text: string;
  tools: ToolCall[];
  traceId: string | null;
  error: string | null;
  pending: boolean;
}

export interface ChatState {
  messages: ChatMessage[];
  streaming: boolean;
  historyError: string | null;
}

export type ChatAction =
  | { type: "reset" }
  | { type: "history_loaded"; messages: ChatMessage[] }
  | { type: "history_failed"; error: string }
  | { type: "sent"; user: ChatMessage; assistant: ChatMessage }
  | { type: "event"; assistantId: string; event: AgentEvent }
  | { type: "failed"; assistantId: string; error: string }
  | { type: "finished"; assistantId: string; stopped: boolean };

export const INITIAL_CHAT_STATE: ChatState = { messages: [], streaming: false, historyError: null };

export function newMessage(role: Role, text: string, pending = false): ChatMessage {
  return { id: crypto.randomUUID(), role, text, tools: [], traceId: null, error: null, pending };
}

function fromHistory(message: HistoryMessage): ChatMessage {
  return { ...message, tools: [], traceId: null, error: null, pending: false };
}

function applyEvent(message: ChatMessage, event: AgentEvent): ChatMessage {
  switch (event.type) {
    case "token":
      return { ...message, text: message.text + event.text };
    case "tool_start":
      if (message.tools.some((t) => t.id === event.id)) return message;
      return {
        ...message,
        tools: [...message.tools, { id: event.id, name: event.name, status: "running", summary: "" }],
      };
    case "tool_end":
      return {
        ...message,
        tools: message.tools.map((t) =>
          t.id === event.id ? { ...t, status: event.ok ? "ok" : "failed", summary: event.summary } : t,
        ),
      };
    case "error":
      return { ...message, error: event.detail };
    case "done":
      return { ...message, traceId: event.traceId };
    case "file_version":
      return message;
  }
}

function finish(message: ChatMessage, stopped: boolean): ChatMessage {
  const summary = stopped ? "Stopped" : "Interrupted";
  return {
    ...message,
    pending: false,
    tools: message.tools.map((t) =>
      t.status === "running" ? { ...t, status: "failed", summary } : t,
    ),
  };
}

/** Pure state transitions for the chat; exported for tests. */
export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  const update = (id: string, fn: (m: ChatMessage) => ChatMessage): ChatMessage[] =>
    state.messages.map((m) => (m.id === id ? fn(m) : m));

  switch (action.type) {
    case "reset":
      return INITIAL_CHAT_STATE;
    case "history_loaded": {
      // Keep turns sent while history was still loading.
      const known = new Set(action.messages.map((m) => m.id));
      return {
        ...state,
        historyError: null,
        messages: [...action.messages, ...state.messages.filter((m) => !known.has(m.id))],
      };
    }
    case "history_failed":
      return { ...state, historyError: action.error };
    case "sent":
      return {
        ...state,
        streaming: true,
        messages: [...state.messages, action.user, action.assistant],
      };
    case "event":
      return { ...state, messages: update(action.assistantId, (m) => applyEvent(m, action.event)) };
    case "failed":
      return { ...state, messages: update(action.assistantId, (m) => ({ ...m, error: action.error })) };
    case "finished":
      return {
        ...state,
        streaming: false,
        messages: update(action.assistantId, (m) => finish(m, action.stopped)),
      };
  }
}

export interface ChatStream extends ChatState {
  send: (text: string) => Promise<void>;
  stop: () => void;
}

/** Chat history plus streaming of new turns from the agent. */
export function useChatStream(
  api: ApiClient,
  sessionId: string | null,
  onFileVersion: (file: StoredFile) => void,
): ChatStream {
  const [state, dispatch] = useReducer(chatReducer, INITIAL_CHAT_STATE);
  const [trackedSession, setTrackedSession] = useState(sessionId);
  const controllerRef = useRef<AbortController | null>(null);
  const onFileVersionRef = useRef(onFileVersion);

  // A different session starts from an empty conversation (reset during render, before paint).
  if (trackedSession !== sessionId) {
    setTrackedSession(sessionId);
    dispatch({ type: "reset" });
  }

  useEffect(() => {
    onFileVersionRef.current = onFileVersion;
  }, [onFileVersion]);

  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    api.listMessages(sessionId).then(
      (history) => {
        if (!cancelled) dispatch({ type: "history_loaded", messages: history.map(fromHistory) });
      },
      (error: unknown) => {
        if (!cancelled) dispatch({ type: "history_failed", error: describeError(error) });
      },
    );
    return () => {
      cancelled = true;
      controllerRef.current?.abort();
    };
  }, [api, sessionId]);

  const send = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!sessionId || !trimmed || controllerRef.current) return;
      const controller = new AbortController();
      controllerRef.current = controller;
      const assistant = newMessage("assistant", "", true);
      dispatch({ type: "sent", user: newMessage("user", trimmed), assistant });
      try {
        await withSpan(
          "ui.message.send",
          { "session.id": sessionId, "message.length": trimmed.length },
          async (run, span) => {
            const body = await run(() => api.sendMessage(sessionId, trimmed, controller.signal));
            for await (const event of readAgentEvents(body)) {
              dispatch({ type: "event", assistantId: assistant.id, event });
              if (event.type === "file_version") onFileVersionRef.current(event.file);
              if (event.type === "done" && event.traceId) {
                span.setAttribute("agent.trace_id", event.traceId);
              }
            }
          },
        );
      } catch (error) {
        if (!controller.signal.aborted) {
          dispatch({ type: "failed", assistantId: assistant.id, error: describeError(error) });
        }
      } finally {
        dispatch({ type: "finished", assistantId: assistant.id, stopped: controller.signal.aborted });
        if (controllerRef.current === controller) controllerRef.current = null;
      }
    },
    [api, sessionId],
  );

  const stop = useCallback(() => {
    controllerRef.current?.abort();
  }, []);

  return { ...state, send, stop };
}
