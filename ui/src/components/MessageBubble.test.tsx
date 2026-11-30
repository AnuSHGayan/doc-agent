import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ChatMessage } from "../hooks/useChatStream";
import { MessageBubble } from "./MessageBubble";

function assistant(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: "a1",
    role: "assistant",
    text: "",
    tools: [],
    traceId: null,
    error: null,
    pending: false,
    ...overrides,
  };
}

function renderBubble(message: ChatMessage, traceUiUrl = "") {
  return render(
    <ol>
      <MessageBubble message={message} traceUiUrl={traceUiUrl} />
    </ol>,
  );
}

describe("MessageBubble", () => {
  it("renders assistant Markdown", () => {
    renderBubble(assistant({ text: "**Total:** 1200\n\n- one\n- two" }));

    expect(screen.getByText("Total:").tagName).toBe("STRONG");
    expect(screen.getAllByRole("listitem").length).toBeGreaterThanOrEqual(2);
  });

  it("does not render raw HTML from the model", () => {
    const { container } = renderBubble(
      assistant({ text: 'Hi <img src=x onerror="alert(1)"> <script>alert(1)</script> there' }),
    );

    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    // The tags are dropped; anything between them survives only as inert text.
    expect(container).toHaveTextContent("Hi alert(1) there");
  });

  it("opens links in a new tab without opener access", () => {
    renderBubble(assistant({ text: "[docs](https://example.com)" }));

    const link = screen.getByRole("link", { name: "docs" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows user text verbatim, not as Markdown", () => {
    renderBubble({ ...assistant({ text: "**not bold**" }), role: "user" });

    expect(screen.getByText("**not bold**")).toBeInTheDocument();
  });

  it("shows tool activity, errors and a trace link", () => {
    renderBubble(
      assistant({
        text: "Done",
        tools: [{ id: "t1", name: "edit_image", status: "ok", summary: "Saved version 2" }],
        error: "Partial failure",
        traceId: "0123456789abcdef0123456789abcdef",
      }),
      "http://jaeger.test",
    );

    expect(screen.getByText("Editing image")).toBeInTheDocument();
    expect(screen.getByText("Saved version 2")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Partial failure");
    expect(screen.getByRole("link", { name: "01234567" })).toHaveAttribute(
      "href",
      "http://jaeger.test/trace/0123456789abcdef0123456789abcdef",
    );
  });

  it("shows a thinking indicator while waiting for the first output", () => {
    renderBubble(assistant({ pending: true }));

    expect(screen.getByText("Thinking…")).toBeInTheDocument();
  });
});
