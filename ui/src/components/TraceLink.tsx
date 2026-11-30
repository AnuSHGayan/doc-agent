import { useCallback, useState } from "react";

interface TraceLinkProps {
  traceId: string;
  traceUiUrl: string;
}

/** Trace ID of a reply: copyable, and linked to the trace viewer when one is configured. */
export function TraceLink({ traceId, traceUiUrl }: TraceLinkProps) {
  const [copied, setCopied] = useState(false);
  const short = traceId.slice(0, 8);

  const copy = useCallback(() => {
    // Undefined outside secure contexts (plain http on a non-localhost host).
    const clipboard = navigator.clipboard as Clipboard | undefined;
    if (!clipboard) {
      console.warn("Clipboard is not available in this context");
      return;
    }
    clipboard.writeText(traceId).then(
      () => {
        setCopied(true);
      },
      (error: unknown) => {
        console.warn("Could not copy trace ID", error);
      },
    );
  }, [traceId]);

  return (
    <div className="trace">
      <span className="muted">Trace</span>
      {traceUiUrl ? (
        <a
          href={`${traceUiUrl}/trace/${encodeURIComponent(traceId)}`}
          target="_blank"
          rel="noopener noreferrer"
          title={traceId}
        >
          {short}
        </a>
      ) : (
        <code title={traceId}>{short}</code>
      )}
      <button type="button" className="link-button" onClick={copy} aria-label="Copy trace ID">
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}
