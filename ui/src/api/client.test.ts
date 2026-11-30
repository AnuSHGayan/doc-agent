import { describe, expect, it } from "vitest";

import { jsonResponse, makeFile, mockFetch } from "../test/fixtures";
import { ApiError, createApiClient } from "./client";

const BASE = "http://agent.test/";

describe("createApiClient", () => {
  it("builds absolute URLs from API paths", () => {
    const api = createApiClient(BASE, mockFetch({}));

    expect(api.url("/api/v1/sessions/s1/files/f1/versions/1/content")).toBe(
      "http://agent.test/api/v1/sessions/s1/files/f1/versions/1/content",
    );
  });

  it("uploads as multipart and returns the stored file", async () => {
    const file = makeFile();
    const fetchFn = mockFetch({ "POST /api/v1/sessions/s1/files": () => jsonResponse(file, 201) });
    const api = createApiClient(BASE, fetchFn);

    const result = await api.uploadFile("s1", new File(["x"], "cat.png"));

    expect(result).toEqual(file);
    const body = fetchFn.mock.calls[0]?.[1]?.body;
    expect(body).toBeInstanceOf(FormData);
  });

  it("raises ApiError with the server's detail and trace id", async () => {
    const api = createApiClient(
      BASE,
      mockFetch({
        "POST /api/v1/sessions/s1/files": () =>
          jsonResponse({ detail: "macro-enabled Office files are not allowed" }, 422, {
            "X-Trace-Id": "abc123",
          }),
      }),
    );

    const error = await api.uploadFile("s1", new File(["x"], "a.docx")).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 422,
      detail: "macro-enabled Office files are not allowed",
      traceId: "abc123",
    });
  });

  it("falls back to a status message when the error body is not JSON", async () => {
    const api = createApiClient(
      BASE,
      mockFetch({
        "GET /api/v1/sessions/s1/files": () => new Response("<html>bad gateway</html>", { status: 502 }),
      }),
    );

    await expect(api.listFiles("s1")).rejects.toMatchObject({ status: 502, detail: "Request failed (502)" });
  });

  it("summarises validation error lists", async () => {
    const api = createApiClient(
      BASE,
      mockFetch({
        "POST /api/v1/sessions/s1/messages": () => jsonResponse({ detail: [{ loc: ["body"] }] }, 422),
      }),
    );

    await expect(
      api.sendMessage("s1", "hi", new AbortController().signal),
    ).rejects.toMatchObject({ detail: "The request was not valid." });
  });

  it("returns null for a session that no longer exists", async () => {
    const api = createApiClient(
      BASE,
      mockFetch({ "GET /api/v1/sessions/gone": () => jsonResponse({ detail: "not found" }, 404) }),
    );

    await expect(api.getSession("gone")).resolves.toBeNull();
  });

  it("propagates other session errors", async () => {
    const api = createApiClient(
      BASE,
      mockFetch({ "GET /api/v1/sessions/s1": () => jsonResponse({ detail: "down" }, 500) }),
    );

    await expect(api.getSession("s1")).rejects.toBeInstanceOf(ApiError);
  });

  it("encodes ids in paths", async () => {
    const fetchFn = mockFetch({
      "DELETE /api/v1/sessions/s%2F1/files/a%2Fb": () => new Response(null, { status: 204 }),
    });

    await createApiClient(BASE, fetchFn).deleteFile("s/1", "a/b");

    expect(fetchFn).toHaveBeenCalledOnce();
  });

  it("sends chat messages as JSON and returns the event stream", async () => {
    const fetchFn = mockFetch({
      "POST /api/v1/sessions/s1/messages": () =>
        new Response("event: done\ndata: {}\n\n", { headers: { "Content-Type": "text/event-stream" } }),
    });

    const body = await createApiClient(BASE, fetchFn).sendMessage("s1", "hello", new AbortController().signal);

    expect(body).toBeInstanceOf(ReadableStream);
    const init = fetchFn.mock.calls[0]?.[1];
    expect(init?.body).toBe(JSON.stringify({ text: "hello" }));
    expect(new Headers(init?.headers).get("Accept")).toBe("text/event-stream");
  });
});
