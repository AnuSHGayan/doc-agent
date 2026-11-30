/** Typed client for the agent API. */

import type { HistoryMessage, Preview, Session, StoredFile } from "./types";

export const TRACE_ID_HEADER = "X-Trace-Id";
/** Every agent route lives under this prefix (`/healthz` does not). */
export const API_PREFIX = "/api/v1";

/** A non-2xx response. `detail` is the server's message when it sent one. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
    readonly traceId: string | null,
  ) {
    super(detail);
    this.name = "ApiError";
  }
}

export type FetchFn = (input: string, init?: RequestInit) => Promise<Response>;

export interface ApiClient {
  createSession(): Promise<Session>;
  /** The session, or `null` if it no longer exists. */
  getSession(sessionId: string): Promise<Session | null>;
  listFiles(sessionId: string): Promise<StoredFile[]>;
  uploadFile(sessionId: string, file: File): Promise<StoredFile>;
  deleteFile(sessionId: string, fileId: string): Promise<void>;
  getPreview(previewUrl: string): Promise<Preview>;
  listMessages(sessionId: string): Promise<HistoryMessage[]>;
  /** Start a chat turn. Resolves once headers arrive; the body is an event stream. */
  sendMessage(sessionId: string, text: string, signal: AbortSignal): Promise<ReadableStream<Uint8Array>>;
  /** Absolute URL for a path returned by the API (e.g. `contentUrl`). */
  url(path: string): string;
}

// Resolve `fetch` at call time so tracing instrumentation that patches it is picked up.
const globalFetch: FetchFn = (input, init) => globalThis.fetch(input, init);

/**
 * Build a client for `baseUrl`. Every method calls `fetch` synchronously before its first
 * `await`, so a fetch issued inside an active tracing span becomes that span's child.
 */
export function createApiClient(baseUrl: string, fetchFn: FetchFn = globalFetch): ApiClient {
  const base = baseUrl.replace(/\/+$/, "");
  const url = (path: string): string => `${base}${path.startsWith("/") ? path : `/${path}`}`;
  const enc = encodeURIComponent;

  async function request(path: string, init?: RequestInit): Promise<Response> {
    const response = await fetchFn(url(path), init);
    if (!response.ok) throw await toApiError(response);
    return response;
  }

  async function json<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await request(path, init);
    return (await response.json()) as T;
  }

  return {
    url,
    createSession: () => json<Session>(`${API_PREFIX}/sessions`, { method: "POST" }),
    async getSession(sessionId) {
      try {
        return await json<Session>(`${API_PREFIX}/sessions/${enc(sessionId)}`);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    listFiles: (sessionId) => json<StoredFile[]>(`${API_PREFIX}/sessions/${enc(sessionId)}/files`),
    uploadFile(sessionId, file) {
      const form = new FormData();
      form.append("file", file, file.name);
      return json<StoredFile>(`${API_PREFIX}/sessions/${enc(sessionId)}/files`, {
        method: "POST",
        body: form,
      });
    },
    async deleteFile(sessionId, fileId) {
      await request(`${API_PREFIX}/sessions/${enc(sessionId)}/files/${enc(fileId)}`, {
        method: "DELETE",
      });
    },
    getPreview: (previewUrl) => json<Preview>(previewUrl),
    listMessages: (sessionId) => json<HistoryMessage[]>(`${API_PREFIX}/sessions/${enc(sessionId)}/messages`),
    async sendMessage(sessionId, text, signal) {
      const response = await request(`${API_PREFIX}/sessions/${enc(sessionId)}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ text }),
        signal,
      });
      if (!response.body) throw new ApiError(response.status, "Empty response from agent", null);
      return response.body;
    },
  };
}

async function toApiError(response: Response): Promise<ApiError> {
  const traceId = response.headers.get(TRACE_ID_HEADER);
  let detail = `Request failed (${response.status} ${response.statusText})`.replace(" )", ")");
  try {
    const body: unknown = await response.json();
    if (typeof body === "object" && body !== null && "detail" in body) {
      const value = body.detail;
      if (typeof value === "string" && value) detail = value;
      // FastAPI validation errors carry a list of problems.
      else if (Array.isArray(value)) detail = "The request was not valid.";
    }
  } catch {
    // The body was not JSON (e.g. a proxy error page); keep the status-based message.
  }
  return new ApiError(response.status, detail, traceId);
}
