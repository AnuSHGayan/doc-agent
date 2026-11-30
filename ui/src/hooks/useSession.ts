import { useCallback, useEffect, useState } from "react";

import type { ApiClient } from "../api/client";
import { describeError } from "../format";
import { withSpan } from "../telemetry";

export const SESSION_STORAGE_KEY = "docAgent.sessionId";

export interface SessionState {
  status: "loading" | "ready" | "error";
  sessionId: string | null;
  error: string | null;
}

const LOADING: SessionState = { status: "loading", sessionId: null, error: null };

function readStoredId(): string | null {
  try {
    return localStorage.getItem(SESSION_STORAGE_KEY);
  } catch (error) {
    console.warn("Session storage unavailable", error);
    return null;
  }
}

function storeId(id: string): void {
  try {
    localStorage.setItem(SESSION_STORAGE_KEY, id);
  } catch (error) {
    console.warn("Could not remember the session", error);
  }
}

/** Resumes the last session if the agent still has it, otherwise starts a new one. */
export function useSession(api: ApiClient): SessionState & { newSession: () => void } {
  const [state, setState] = useState<SessionState>(LOADING);

  const create = useCallback(
    () =>
      withSpan("ui.session.create", {}, async (run, span) => {
        const session = await run(() => api.createSession());
        span.setAttribute("session.id", session.id);
        storeId(session.id);
        return session.id;
      }),
    [api],
  );

  useEffect(() => {
    let cancelled = false;
    const resume = async (): Promise<string> => {
      const saved = readStoredId();
      if (saved) {
        const existing = await api.getSession(saved);
        if (existing) return existing.id;
      }
      return create();
    };
    resume().then(
      (sessionId) => {
        if (!cancelled) setState({ status: "ready", sessionId, error: null });
      },
      (error: unknown) => {
        if (!cancelled) setState({ status: "error", sessionId: null, error: describeError(error) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, create]);

  const newSession = useCallback(() => {
    setState(LOADING);
    create().then(
      (sessionId) => {
        setState({ status: "ready", sessionId, error: null });
      },
      (error: unknown) => {
        setState({ status: "error", sessionId: null, error: describeError(error) });
      },
    );
  }, [create]);

  return { ...state, newSession };
}
