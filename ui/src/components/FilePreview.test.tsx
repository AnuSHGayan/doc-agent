import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Preview } from "../api/types";
import { makeFile, makeVersion } from "../test/fixtures";
import { FilePreview } from "./FilePreview";

const docx = makeFile({ name: "report.docx", kind: "docx" });
const version = makeVersion();
const preview: Preview = {
  fileId: "f1",
  version: 1,
  kind: "docx",
  pageCount: 1,
  width: null,
  height: null,
  pages: [{ index: 0, title: "Section 1", text: "<b>not bold</b>", truncated: true }],
};

describe("FilePreview", () => {
  it("shows images from the content URL", () => {
    render(
      <FilePreview
        file={makeFile()}
        version={version}
        preview={{ status: "idle" }}
        contentUrl="http://agent.test/c"
        onDownload={vi.fn()}
      />,
    );

    expect(screen.getByRole("img", { name: "cat.png, version 1" })).toHaveAttribute("src", "http://agent.test/c");
  });

  it("renders document text as plain text, never HTML", () => {
    const { container } = render(
      <FilePreview
        file={docx}
        version={version}
        preview={{ status: "ready", preview }}
        contentUrl="http://agent.test/c"
        onDownload={vi.fn()}
      />,
    );

    expect(screen.getByText("<b>not bold</b>")).toBeInTheDocument();
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText("Preview truncated.")).toBeInTheDocument();
  });

  it("shows preview errors", () => {
    render(
      <FilePreview
        file={docx}
        version={version}
        preview={{ status: "error", error: "docx file could not be parsed" }}
        contentUrl="http://agent.test/c"
        onDownload={vi.fn()}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("docx file could not be parsed");
  });

  it("offers a download link", () => {
    render(
      <FilePreview
        file={docx}
        version={version}
        preview={{ status: "loading" }}
        contentUrl="http://agent.test/c"
        onDownload={vi.fn()}
      />,
    );

    expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute("href", "http://agent.test/c");
    expect(screen.getByText("Loading preview…")).toBeInTheDocument();
  });
});
