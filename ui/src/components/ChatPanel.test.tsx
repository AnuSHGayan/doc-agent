import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ChatPanel } from "./ChatPanel";

const baseProps = {
  messages: [],
  streaming: false,
  disabled: false,
  historyError: null,
  traceUiUrl: "",
  onSend: vi.fn(),
  onStop: vi.fn(),
};

describe("ChatPanel", () => {
  it("sends on Enter and clears the draft", async () => {
    const onSend = vi.fn();
    render(<ChatPanel {...baseProps} onSend={onSend} />);
    const input = screen.getByLabelText("Message");

    await userEvent.type(input, "Summarise the PDF{Enter}");

    expect(onSend).toHaveBeenCalledWith("Summarise the PDF");
    expect(input).toHaveValue("");
  });

  it("adds a new line on Shift+Enter instead of sending", async () => {
    const onSend = vi.fn();
    render(<ChatPanel {...baseProps} onSend={onSend} />);

    await userEvent.type(screen.getByLabelText("Message"), "line 1{Shift>}{Enter}{/Shift}line 2");

    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Message")).toHaveValue("line 1\nline 2");
  });

  it("disables Send for an empty draft", () => {
    render(<ChatPanel {...baseProps} />);

    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("offers Stop while a reply is streaming", async () => {
    const onStop = vi.fn();
    render(<ChatPanel {...baseProps} streaming onStop={onStop} />);

    expect(screen.queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));

    expect(onStop).toHaveBeenCalledOnce();
  });

  it("shows a history error without blocking the chat", () => {
    render(<ChatPanel {...baseProps} historyError="timeout" />);

    expect(screen.getByRole("alert")).toHaveTextContent("Could not load earlier messages: timeout");
    expect(screen.getByLabelText("Message")).toBeEnabled();
  });
});
