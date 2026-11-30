import type { FileVersion, StoredFile } from "../api/types";
import { formatBytes, formatDate } from "../format";

interface VersionHistoryProps {
  file: StoredFile;
  selectedVersion: number | null;
  contentUrl: (version: FileVersion) => string;
  onSelect: (version: number) => void;
  onDownload: (version: FileVersion) => void;
}

/** All versions of a file, newest first. Each can be previewed or downloaded. */
export function VersionHistory({
  file,
  selectedVersion,
  contentUrl,
  onSelect,
  onDownload,
}: VersionHistoryProps) {
  const newestFirst = [...file.versions].sort((a, b) => b.version - a.version);
  return (
    <section className="versions" aria-label="Version history">
      <h3 className="section-title">Versions</h3>
      <ol className="version-list">
        {newestFirst.map((version) => {
          const selected = version.version === selectedVersion;
          return (
            <li key={version.version} className={`version${selected ? " version--selected" : ""}`}>
              <button
                type="button"
                className="version__select"
                aria-pressed={selected}
                onClick={() => {
                  onSelect(version.version);
                }}
              >
                <span className="version__number">v{version.version}</span>{" "}
                <span className="version__author">{version.createdBy === "agent" ? "Agent" : "You"}</span>{" "}
                {version.note && <span className="version__note">{version.note}</span>}{" "}
                <span className="version__meta">
                  {formatDate(version.createdAt)} · {formatBytes(version.sizeBytes)}
                </span>
              </button>
              <a
                className="icon-button"
                href={contentUrl(version)}
                aria-label={`Download version ${version.version}`}
                onClick={() => {
                  onDownload(version);
                }}
              >
                ⬇
              </a>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
