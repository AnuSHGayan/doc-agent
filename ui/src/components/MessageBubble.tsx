import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";

import type { ChatMessage } from "../hooks/useChatStream";
import { ToolActivity } from "./ToolActivity";
import { TraceLink } from "./TraceLink";

// Links from model output open in a new tab without access to this page.
const MARKDOWN_COMPONENTS: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
};

interface MessageBubbleProps {
  message: ChatMessage;
  traceUiUrl: string;
}

/** One chat turn. Assistant text is Markdown with raw HTML dropped. */
export const MessageBubble = memo(function MessageBubble({ message, traceUiUrl }: MessageBubbleProps) {
  if (message.role === "user") {
    return (
      <li className="message message--user">
        <span className="visually-hidden">You said:</span>
        <p className="message__text">{message.text}</p>
      </li>
    );
  }

  const thinking = message.pending && !message.text && message.tools.length === 0;
  return (
    <li className="message message--assistant" aria-busy={message.pending}>
      <span className="visually-hidden">Agent said:</span>
      <ToolActivity tools={message.tools} />
      {thinking && <p className="muted typing">Thinking…</p>}
      {message.text && (
        <div className="markdown">
          <ReactMarkdown skipHtml components={MARKDOWN_COMPONENTS}>
            {message.text}
          </ReactMarkdown>
        </div>
      )}
      {message.error && (
        <p className="error" role="alert">
          {message.error}
        </p>
      )}
      {message.traceId && <TraceLink traceId={message.traceId} traceUiUrl={traceUiUrl} />}
    </li>
  );
});
