import { vi } from "vitest";

import type { FetchFn } from "../api/client";
import type { FileVersion, StoredFile } from "../api/types";

export function makeVersion(overrides: Partial<FileVersion> = {}): FileVersion {
  const version = overrides.version ?? 1;
  return {
    version,
    mime: "image/png",
    extension: "png",
    sizeBytes: 2048,
    pageCount: null,
    createdBy: "user",
    note: null,
    createdAt: "2026-11-08T10:00:00Z",
    contentUrl: `/api/v1/sessions/s1/files/f1/versions/${version}/content`,
    previewUrl: `/api/v1/sessions/s1/files/f1/versions/${version}/preview`,
    ...overrides,
  };
}

export function makeFile(overrides: Partial<StoredFile> = {}): StoredFile {
  const versions = overrides.versions ?? [makeVersion()];
  return {
    id: "f1",
    sessionId: "s1",
    name: "cat.png",
    kind: "image",
    createdAt: "2026-11-08T10:00:00Z",
    latestVersion: versions.length,
    versions,
    ...overrides,
  };
}

export function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

/** An event-stream response that delivers `chunks` exactly as split. */
export function streamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

export function sse(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

type Route = (init: RequestInit | undefined) => Response | Promise<Response>;

/** A fetch mock that routes by "METHOD path" and fails loudly on anything unexpected. */
export function mockFetch(routes: Record<string, Route>) {
  return vi.fn<FetchFn>((input, init) => {
    const method = init?.method ?? "GET";
    const path = new URL(input).pathname;
    const route = routes[`${method} ${path}`];
    if (!route) return Promise.reject(new Error(`Unexpected request: ${method} ${path}`));
    return Promise.resolve(route(init));
  });
}
