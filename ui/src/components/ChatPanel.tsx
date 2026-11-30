import { type KeyboardEvent, type SubmitEvent, useCallback, useId, useState } from "react";

import type { ChatMessage } from "../hooks/useChatStream";
import { MessageBubble } from "./MessageBubble";

interface ChatPanelProps {
  messages: ChatMessage[];
  streaming: boolean;
  disabled: boolean;
  historyError: string | null;
  traceUiUrl: string;
  onSend: (text: string) => void;
  onStop: () => void;
}

/** Conversation log and message composer. Enter sends; Shift+Enter adds a new line. */
export function ChatPanel({
  messages,
  streaming,
  disabled,
  historyError,
  traceUiUrl,
  onSend,
  onStop,
}: ChatPanelProps) {
  const inputId = useId();
  const [draft, setDraft] = useState("");
  const canSend = !disabled && !streaming && draft.trim().length > 0;

  const submit = useCallback(() => {
    if (!canSend) return;
    onSend(draft);
    setDraft("");
  }, [canSend, draft, onSend]);

  const handleSubmit = useCallback(
    (event: SubmitEvent<HTMLFormElement>) => {
      event.preventDefault();
      submit();
    },
    [submit],
  );

  const handleKeyDown = useCallback(
    (event: KeyboardEvent<HTMLTextAreaElement>) => {
      if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
        event.preventDefault();
        submit();
      }
    },
    [submit],
  );

  return (
    <div className="chat">
      {/* column-reverse keeps the view pinned to the newest message without scripting. */}
      <div className="chat__scroll">
        <div>
          {historyError && (
            <p className="error" role="alert">
              Could not load earlier messages: {historyError}
            </p>
          )}
          {messages.length === 0 ? (
            <div className="chat__empty">
              <p>Upload a file, then ask about it or ask for a change.</p>
              <p className="muted">
                e.g. “Summarise this PDF”, “Make the background blue”, “Fix the typos in section 2”.
              </p>
            </div>
          ) : (
            <ol className="messages" role="log" aria-live="polite" aria-label="Conversation">
              {messages.map((message) => (
                <MessageBubble key={message.id} message={message} traceUiUrl={traceUiUrl} />
              ))}
            </ol>
          )}
        </div>
      </div>

      <form className="composer" onSubmit={handleSubmit}>
        <label htmlFor={inputId} className="visually-hidden">
          Message
        </label>
        <textarea
          id={inputId}
          className="composer__input"
          rows={2}
          placeholder={disabled ? "Connecting…" : "Ask about your files or request an edit"}
          value={draft}
          disabled={disabled}
          onChange={(event) => {
            setDraft(event.target.value);
          }}
          onKeyDown={handleKeyDown}
        />
        {streaming ? (
          <button type="button" className="button" onClick={onStop}>
            Stop
          </button>
        ) : (
          <button type="submit" className="button button--primary" disabled={!canSend}>
            Send
          </button>
        )}
      </form>
    </div>
  );
}
