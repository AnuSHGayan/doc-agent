import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { createApiClient } from "../api/client";
import { jsonResponse, mockFetch } from "../test/fixtures";
import { SESSION_STORAGE_KEY, useSession } from "./useSession";

const BASE = "http://agent.test";
const created = { id: "new-1", createdAt: "2026-11-08T10:00:00Z" };

afterEach(() => {
  localStorage.clear();
});

describe("useSession", () => {
  it("resumes the stored session when the agent still has it", async () => {
    localStorage.setItem(SESSION_STORAGE_KEY, "old-1");
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/old-1": () => jsonResponse({ id: "old-1", createdAt: created.createdAt }),
    });

    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useSession(api));

    await waitFor(() => {
      expect(result.current).toMatchObject({ status: "ready", sessionId: "old-1" });
    });
  });

  it("creates and remembers a new session when the stored one is gone", async () => {
    localStorage.setItem(SESSION_STORAGE_KEY, "gone");
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/gone": () => jsonResponse({ detail: "not found" }, 404),
      "POST /api/v1/sessions": () => jsonResponse(created, 201),
    });

    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useSession(api));

    await waitFor(() => {
      expect(result.current.sessionId).toBe("new-1");
    });
    expect(localStorage.getItem(SESSION_STORAGE_KEY)).toBe("new-1");
  });

  it("starts a fresh session on demand", async () => {
    let next = 0;
    const fetchFn = mockFetch({
      "POST /api/v1/sessions": () => jsonResponse({ ...created, id: `s${String(++next)}` }, 201),
    });
    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useSession(api));
    await waitFor(() => {
      expect(result.current.status).toBe("ready");
    });
    const first = result.current.sessionId;

    act(() => {
      result.current.newSession();
    });

    // newSession() passes through { status: "loading", sessionId: null }, so wait for the
    // specific new id rather than "not the first id", which null would also satisfy.
    await waitFor(() => {
      expect(result.current).toMatchObject({ status: "ready", sessionId: "s2" });
    });
    expect(first).toBe("s1");
  });

  it("reports an error when the agent is unreachable", async () => {
    const fetchFn = mockFetch({ "POST /api/v1/sessions": () => Promise.reject(new TypeError("fetch failed")) });

    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useSession(api));

    await waitFor(() => {
      expect(result.current.status).toBe("error");
    });
    expect(result.current.error).toMatch(/Could not reach the agent/);
  });
});
