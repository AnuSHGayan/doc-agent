import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { makeFile, makeVersion } from "../test/fixtures";
import { FileList } from "./FileList";

const files = [
  makeFile(),
  makeFile({
    id: "f2",
    name: "report.docx",
    kind: "docx",
    versions: [makeVersion(), makeVersion({ version: 2, createdBy: "agent" })],
  }),
];

describe("FileList", () => {
  it("shows each file with its kind and latest version", () => {
    render(<FileList files={files} selectedFileId="f2" onSelect={vi.fn()} onDelete={vi.fn()} />);

    const report = screen.getByRole("button", { name: /^Word report\.docx/ });
    expect(report).toHaveTextContent("Word");
    expect(report).toHaveTextContent("v2");
    expect(report).toHaveAttribute("aria-current", "true");
  });

  it("selects the latest version when a file is clicked", async () => {
    const onSelect = vi.fn();
    render(<FileList files={files} selectedFileId={null} onSelect={onSelect} onDelete={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /^Word report\.docx/ }));

    expect(onSelect).toHaveBeenCalledWith("f2", 2);
  });

  it("asks for confirmation before deleting", async () => {
    const onDelete = vi.fn();
    render(<FileList files={files} selectedFileId={null} onSelect={vi.fn()} onDelete={onDelete} />);

    await userEvent.click(screen.getByRole("button", { name: "Delete cat.png" }));
    expect(onDelete).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(onDelete).toHaveBeenCalledWith("f1");
  });

  it("can cancel a delete", async () => {
    const onDelete = vi.fn();
    render(<FileList files={files} selectedFileId={null} onSelect={vi.fn()} onDelete={onDelete} />);

    await userEvent.click(screen.getByRole("button", { name: "Delete cat.png" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onDelete).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Delete cat.png" })).toBeInTheDocument();
  });

  it("shows an empty state", () => {
    render(<FileList files={[]} selectedFileId={null} onSelect={vi.fn()} onDelete={vi.fn()} />);

    expect(screen.getByText(/No files yet/)).toBeInTheDocument();
  });
});
