import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { FileVersion } from "../api/types";
import { makeFile, makeVersion } from "../test/fixtures";
import { VersionHistory } from "./VersionHistory";

const file = makeFile({
  versions: [
    makeVersion({ version: 1 }),
    makeVersion({ version: 2, createdBy: "agent", note: "Made the background blue" }),
  ],
});
const contentUrl = (v: FileVersion) => `http://agent.test${v.contentUrl}`;

describe("VersionHistory", () => {
  it("lists versions newest first with author and note", () => {
    render(
      <VersionHistory file={file} selectedVersion={2} contentUrl={contentUrl} onSelect={vi.fn()} onDownload={vi.fn()} />,
    );

    const buttons = within(screen.getByRole("list")).getAllByRole("button");
    expect(buttons[0]).toHaveTextContent("v2");
    expect(buttons[0]).toHaveTextContent("Agent");
    expect(buttons[0]).toHaveTextContent("Made the background blue");
    expect(buttons[0]).toHaveAttribute("aria-pressed", "true");
    expect(buttons[1]).toHaveTextContent("You");
    expect(buttons[1]).toHaveAttribute("aria-pressed", "false");
  });

  it("selects a version for preview", async () => {
    const onSelect = vi.fn();
    render(
      <VersionHistory file={file} selectedVersion={2} contentUrl={contentUrl} onSelect={onSelect} onDownload={vi.fn()} />,
    );

    await userEvent.click(screen.getByRole("button", { name: /^v1/ }));

    expect(onSelect).toHaveBeenCalledWith(1);
  });

  it("links each version to its download", () => {
    render(
      <VersionHistory file={file} selectedVersion={2} contentUrl={contentUrl} onSelect={vi.fn()} onDownload={vi.fn()} />,
    );

    expect(screen.getByRole("link", { name: "Download version 1" })).toHaveAttribute(
      "href",
      "http://agent.test/api/v1/sessions/s1/files/f1/versions/1/content",
    );
  });
});
