/** Client-side upload rules. The server is authoritative; this only catches obvious mistakes. */

export const SUPPORTED_EXTENSIONS = [
  "png",
  "jpg",
  "jpeg",
  "webp",
  "pdf",
  "docx",
  "xlsx",
  "pptx",
  "txt",
  "md",
  "csv",
  "json",
] as const;

/** Value for `<input type="file" accept>`. */
export const ACCEPT = SUPPORTED_EXTENSIONS.map((ext) => `.${ext}`).join(",");

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot + 1).toLowerCase();
}

/** Reason the file cannot be uploaded, or `null` if it may be sent to the server. */
export function rejectReason(file: File): string | null {
  if (file.size === 0) return "File is empty.";
  const ext = extensionOf(file.name);
  if (!(SUPPORTED_EXTENSIONS as readonly string[]).includes(ext)) {
    return `Unsupported file type${ext ? ` ".${ext}"` : ""}. Supported: ${SUPPORTED_EXTENSIONS.join(", ")}.`;
  }
  return null;
}
