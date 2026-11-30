/** Wire types for the agent API. JSON is camelCase. */

export type FileKind = "image" | "pdf" | "docx" | "xlsx" | "pptx" | "text";
export type Author = "user" | "agent";
export type Role = "user" | "assistant";

export interface Session {
  id: string;
  createdAt: string;
}

export interface FileVersion {
  version: number;
  mime: string;
  extension: string;
  sizeBytes: number;
  pageCount: number | null;
  createdBy: Author;
  note: string | null;
  createdAt: string;
  /** Path relative to the agent base URL. */
  contentUrl: string;
  /** Path relative to the agent base URL. */
  previewUrl: string;
}

export interface StoredFile {
  id: string;
  sessionId: string;
  name: string;
  kind: FileKind;
  createdAt: string;
  latestVersion: number;
  versions: FileVersion[];
}

export interface PreviewPage {
  index: number;
  title: string | null;
  text: string;
  truncated: boolean;
}

export interface Preview {
  fileId: string;
  version: number;
  kind: FileKind;
  pageCount: number | null;
  width: number | null;
  height: number | null;
  pages: PreviewPage[];
}

export interface HistoryMessage {
  id: string;
  role: Role;
  text: string;
}

/** Events streamed by `POST /api/v1/sessions/{id}/messages`. */
export type AgentEvent =
  | { type: "token"; text: string }
  | { type: "tool_start"; id: string; name: string; args: Record<string, unknown> }
  | { type: "tool_end"; id: string; name: string; ok: boolean; summary: string }
  | { type: "file_version"; file: StoredFile }
  | { type: "error"; detail: string }
  | { type: "done"; traceId: string | null };
