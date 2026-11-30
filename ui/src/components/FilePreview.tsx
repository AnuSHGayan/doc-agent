import type { FileVersion, StoredFile } from "../api/types";
import type { PreviewState } from "../hooks/useFiles";

interface FilePreviewProps {
  file: StoredFile;
  version: FileVersion;
  preview: PreviewState;
  contentUrl: string;
  onDownload: () => void;
}

/** Shows the selected version. Document content is rendered as plain text only. */
export function FilePreview({ file, version, preview, contentUrl, onDownload }: FilePreviewProps) {
  return (
    <section className="preview" aria-label={`Preview of ${file.name}`}>
      <header className="preview__header">
        <h2 className="preview__title">
          {file.name} <span className="muted">v{version.version}</span>
        </h2>
        <a className="button button--small" href={contentUrl} onClick={onDownload}>
          Download
        </a>
      </header>
      {file.kind === "image" ? (
        <img
          className="preview__image"
          src={contentUrl}
          alt={`${file.name}, version ${version.version}`}
        />
      ) : (
        <DocumentPreview kind={file.kind} preview={preview} />
      )}
    </section>
  );
}

function DocumentPreview({ kind, preview }: { kind: StoredFile["kind"]; preview: PreviewState }) {
  switch (preview.status) {
    case "idle":
      return null;
    case "loading":
      return <p className="muted">Loading preview…</p>;
    case "error":
      return (
        <p className="error" role="alert">
          {preview.error}
        </p>
      );
    case "ready":
      return (
        <div className="preview__pages">
          {kind === "pdf" && (
            <p className="muted">Extracted text is shown below. Download the file for the original layout.</p>
          )}
          {preview.preview.pages.length === 0 && <p className="muted">No text content.</p>}
          {preview.preview.pages.map((page) => (
            <article key={page.index} className="page">
              {page.title && <h3 className="page__title">{page.title}</h3>}
              <pre className="page__text">{page.text}</pre>
              {page.truncated && <p className="muted">Preview truncated.</p>}
            </article>
          ))}
        </div>
      );
  }
}
