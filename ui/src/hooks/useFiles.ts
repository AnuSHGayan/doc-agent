import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiClient } from "../api/client";
import type { FileVersion, Preview, StoredFile } from "../api/types";
import { extensionOf, rejectReason } from "../files";
import { describeError } from "../format";
import { withSpan } from "../telemetry";

export interface UploadItem {
  id: string;
  name: string;
  status: "uploading" | "done" | "error";
  error: string | null;
}

export interface Selection {
  fileId: string;
  version: number;
}

export type PreviewState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; preview: Preview }
  | { status: "error"; error: string };

export interface FilesState {
  files: StoredFile[];
  filesError: string | null;
  uploads: UploadItem[];
  selection: Selection | null;
  selectedFile: StoredFile | null;
  selectedVersion: FileVersion | null;
  preview: PreviewState;
  upload: (files: File[]) => Promise<void>;
  remove: (fileId: string) => Promise<void>;
  select: (fileId: string, version: number) => void;
  /** Merge a file returned by the agent (new version) and show its latest version. */
  applyFileVersion: (file: StoredFile) => void;
  dismissUpload: (id: string) => void;
}

/** Server listing first, then files added locally while the listing was in flight. */
const mergeListing = (listing: StoredFile[], current: StoredFile[]): StoredFile[] => {
  const listed = new Set(listing.map((f) => f.id));
  return [...listing, ...current.filter((f) => !listed.has(f.id))];
};

const upsert = (files: StoredFile[], file: StoredFile): StoredFile[] =>
  files.some((f) => f.id === file.id)
    ? files.map((f) => (f.id === file.id ? file : f))
    : [...files, file];

/** Files of the current session: listing, uploads, deletion, selection and previews. */
export function useFiles(api: ApiClient, sessionId: string | null): FilesState {
  const [files, setFiles] = useState<StoredFile[]>([]);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [preview, setPreview] = useState<PreviewState>({ status: "idle" });
  const [trackedSession, setTrackedSession] = useState(sessionId);
  // Only the most recent preview request may update state.
  const previewRequest = useRef(0);

  // A different session starts empty (reset during render, before paint).
  if (trackedSession !== sessionId) {
    setTrackedSession(sessionId);
    setFiles([]);
    setFilesError(null);
    setUploads([]);
    setSelection(null);
    setPreview({ status: "idle" });
  }

  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    api.listFiles(sessionId).then(
      (list) => {
        if (cancelled) return;
        setFiles((current) => mergeListing(list, current));
        setFilesError(null);
      },
      (error: unknown) => {
        if (!cancelled) setFilesError(describeError(error));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, sessionId]);

  const showVersion = useCallback(
    (file: StoredFile, version: number, trigger: "user" | "agent") => {
      setSelection({ fileId: file.id, version });
      const entry = file.versions.find((v) => v.version === version);
      const request = ++previewRequest.current;
      const attributes = {
        "file.id": file.id,
        "file.kind": file.kind,
        "file.version": version,
        "ui.trigger": trigger,
      };
      if (!entry || file.kind === "image") {
        setPreview({ status: "idle" });
        void withSpan("ui.version.select", attributes, () => Promise.resolve());
        return;
      }
      setPreview({ status: "loading" });
      withSpan("ui.version.select", attributes, (run) =>
        run(() => api.getPreview(entry.previewUrl)),
      ).then(
        (data) => {
          if (request === previewRequest.current) setPreview({ status: "ready", preview: data });
        },
        (error: unknown) => {
          if (request === previewRequest.current) {
            setPreview({ status: "error", error: describeError(error) });
          }
        },
      );
    },
    [api],
  );

  const uploadOne = useCallback(
    async (target: string, file: File) => {
      const id = crypto.randomUUID();
      const reason = rejectReason(file);
      setUploads((items) => [
        ...items,
        { id, name: file.name, status: reason ? "error" : "uploading", error: reason },
      ]);
      if (reason) return;
      try {
        const stored = await withSpan(
          "ui.file.upload",
          {
            "session.id": target,
            "file.size_bytes": file.size,
            "file.extension": extensionOf(file.name),
          },
          async (run, span) => {
            const result = await run(() => api.uploadFile(target, file));
            span.setAttributes({ "file.id": result.id, "file.kind": result.kind });
            return result;
          },
        );
        setFiles((current) => upsert(current, stored));
        setUploads((items) =>
          items.map((item) => (item.id === id ? { ...item, status: "done" } : item)),
        );
        showVersion(stored, stored.latestVersion, "user");
      } catch (error) {
        const message = describeError(error);
        setUploads((items) =>
          items.map((item) =>
            item.id === id ? { ...item, status: "error", error: message } : item,
          ),
        );
      }
    },
    [api, showVersion],
  );

  const upload = useCallback(
    async (selected: File[]) => {
      if (!sessionId) return;
      // Sequential, so the files appear in the order the user chose them.
      for (const file of selected) await uploadOne(sessionId, file);
    },
    [sessionId, uploadOne],
  );

  const remove = useCallback(
    async (fileId: string) => {
      if (!sessionId) return;
      try {
        await withSpan("ui.file.delete", { "session.id": sessionId, "file.id": fileId }, (run) =>
          run(() => api.deleteFile(sessionId, fileId)),
        );
        setFiles((current) => current.filter((f) => f.id !== fileId));
        setSelection((current) => (current?.fileId === fileId ? null : current));
        setFilesError(null);
      } catch (error) {
        setFilesError(describeError(error));
      }
    },
    [api, sessionId],
  );

  const select = useCallback(
    (fileId: string, version: number) => {
      const file = files.find((f) => f.id === fileId);
      if (file) showVersion(file, version, "user");
    },
    [files, showVersion],
  );

  const applyFileVersion = useCallback(
    (file: StoredFile) => {
      setFiles((current) => upsert(current, file));
      showVersion(file, file.latestVersion, "agent");
    },
    [showVersion],
  );

  const dismissUpload = useCallback((id: string) => {
    setUploads((items) => items.filter((item) => item.id !== id));
  }, []);

  const selectedFile = selection ? (files.find((f) => f.id === selection.fileId) ?? null) : null;
  const selectedVersion =
    selectedFile?.versions.find((v) => v.version === selection?.version) ?? null;

  return {
    files,
    filesError,
    uploads,
    selection,
    selectedFile,
    selectedVersion,
    preview,
    upload,
    remove,
    select,
    applyFileVersion,
    dismissUpload,
  };
}
