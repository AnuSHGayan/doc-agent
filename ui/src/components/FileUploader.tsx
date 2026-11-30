import { type ChangeEvent, type DragEvent, useCallback, useId, useState } from "react";

import { ACCEPT } from "../files";
import type { UploadItem } from "../hooks/useFiles";

interface FileUploaderProps {
  disabled: boolean;
  uploads: UploadItem[];
  onFiles: (files: File[]) => void;
  onDismiss: (id: string) => void;
}

const STATUS_TEXT: Record<UploadItem["status"], string> = {
  uploading: "Uploading…",
  done: "Uploaded",
  error: "Failed",
};

/** Drag-and-drop area plus a file button. Shows the status of each upload. */
export function FileUploader({ disabled, uploads, onFiles, onDismiss }: FileUploaderProps) {
  const inputId = useId();
  const [dragging, setDragging] = useState(false);
  // Remounting the input clears it, so choosing the same file again still fires onChange.
  const [inputKey, setInputKey] = useState(0);

  const handleChange = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const files = Array.from(event.target.files ?? []);
      setInputKey((key) => key + 1);
      if (files.length > 0) onFiles(files);
    },
    [onFiles],
  );

  const handleDragOver = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      event.preventDefault();
      if (!disabled) setDragging(true);
    },
    [disabled],
  );

  const handleDragLeave = useCallback(() => {
    setDragging(false);
  }, []);

  const handleDrop = useCallback(
    (event: DragEvent<HTMLDivElement>) => {
      event.preventDefault();
      setDragging(false);
      const files = Array.from(event.dataTransfer.files);
      if (!disabled && files.length > 0) onFiles(files);
    },
    [disabled, onFiles],
  );

  return (
    <div className="uploader">
      {/* Dropping is a pointer-only shortcut; the native file button below is the accessible path. */}
      {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions */}
      <div
        className={`dropzone${dragging ? " dropzone--active" : ""}${disabled ? " dropzone--disabled" : ""}`}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        <p className="dropzone__hint">Drop images or documents here</p>
        <label htmlFor={inputId} className={`button${disabled ? " button--disabled" : ""}`}>
          Choose files
          <input
            key={inputKey}
            id={inputId}
            type="file"
            multiple
            accept={ACCEPT}
            disabled={disabled}
            onChange={handleChange}
            className="visually-hidden"
          />
        </label>
        <p className="dropzone__types">PNG, JPEG, WebP, PDF, Word, Excel, PowerPoint, TXT, MD, CSV, JSON</p>
      </div>

      {uploads.length > 0 && (
        <ul className="uploads" aria-label="Uploads" aria-live="polite">
          {uploads.map((item) => (
            <li key={item.id} className={`upload upload--${item.status}`}>
              <span className="upload__name">{item.name}</span>
              <span className="upload__status">{STATUS_TEXT[item.status]}</span>
              {item.error && <span className="upload__error">{item.error}</span>}
              {item.status !== "uploading" && (
                <button
                  type="button"
                  className="icon-button"
                  aria-label={`Dismiss ${item.name}`}
                  onClick={() => {
                    onDismiss(item.id);
                  }}
                >
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
