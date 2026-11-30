import { useState } from "react";

import type { StoredFile } from "../api/types";
import { kindLabel } from "../format";

interface FileListProps {
  files: StoredFile[];
  selectedFileId: string | null;
  onSelect: (fileId: string, version: number) => void;
  onDelete: (fileId: string) => void;
}

/** Session files. Deleting asks for confirmation inline. */
export function FileList({ files, selectedFileId, onSelect, onDelete }: FileListProps) {
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  if (files.length === 0) {
    return <p className="muted">No files yet. Upload one to get started.</p>;
  }

  return (
    <ul className="file-list" aria-label="Files">
      {files.map((file) => {
        const selected = file.id === selectedFileId;
        return (
          <li key={file.id} className={`file-item${selected ? " file-item--selected" : ""}`}>
            <button
              type="button"
              className="file-item__select"
              aria-current={selected ? "true" : undefined}
              onClick={() => {
                onSelect(file.id, file.latestVersion);
              }}
            >
              <span className={`kind-badge kind-badge--${file.kind}`}>{kindLabel(file.kind)}</span>{" "}
              <span className="file-item__name">{file.name}</span>{" "}
              <span className="file-item__version">v{file.latestVersion}</span>
            </button>
            {confirmingId === file.id ? (
              <span className="file-item__confirm" role="group" aria-label={`Confirm deleting ${file.name}`}>
                <button
                  type="button"
                  className="button button--danger button--small"
                  onClick={() => {
                    setConfirmingId(null);
                    onDelete(file.id);
                  }}
                >
                  Delete
                </button>
                <button
                  type="button"
                  className="button button--small"
                  onClick={() => {
                    setConfirmingId(null);
                  }}
                >
                  Cancel
                </button>
              </span>
            ) : (
              <button
                type="button"
                className="icon-button"
                aria-label={`Delete ${file.name}`}
                onClick={() => {
                  setConfirmingId(file.id);
                }}
              >
                🗑
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}
