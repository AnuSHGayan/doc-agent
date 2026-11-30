/** Display helpers. */

import { ApiError } from "./api/client";
import type { FileKind } from "./api/types";

const KIND_LABELS: Record<FileKind, string> = {
  image: "Image",
  pdf: "PDF",
  docx: "Word",
  xlsx: "Excel",
  pptx: "PowerPoint",
  text: "Text",
};

export function kindLabel(kind: FileKind): string {
  return KIND_LABELS[kind];
}

const TOOL_LABELS: Record<string, string> = {
  list_files: "Listing files",
  read_document: "Reading document",
  view_image: "Looking at image",
  edit_image: "Editing image",
  transform_image: "Transforming image",
  edit_docx: "Editing Word document",
  edit_xlsx: "Editing spreadsheet",
  edit_pptx: "Editing slides",
  edit_text: "Editing text",
  create_document: "Creating document",
};

/** Human label for an agent tool; unknown tools fall back to their name. */
export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name.replace(/_/g, " ");
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const DATE_FORMAT = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function formatDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : DATE_FORMAT.format(date);
}

/** User-facing message for any thrown value. Server details are shown as-is. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof TypeError) return "Could not reach the agent. Check that it is running.";
  if (error instanceof Error && error.message) return error.message;
  return "Something went wrong.";
}
