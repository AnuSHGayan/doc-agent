import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { createApiClient } from "../api/client";
import { useFiles } from "../hooks/useFiles";
import { jsonResponse, makeFile, mockFetch } from "../test/fixtures";
import { FileUploader } from "./FileUploader";

function Harness({ fetchFn }: { fetchFn: ReturnType<typeof mockFetch> }) {
  // One client per mount, as in the app (where it comes from context).
  const [api] = useState(() => createApiClient("http://agent.test", fetchFn));
  const files = useFiles(api, "s1");
  return (
    <>
      <FileUploader
        disabled={false}
        uploads={files.uploads}
        onFiles={(list) => {
          void files.upload(list);
        }}
        onDismiss={files.dismissUpload}
      />
      <p data-testid="count">{files.files.length}</p>
    </>
  );
}

describe("FileUploader", () => {
  it("uploads chosen files and shows them as uploaded", async () => {
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([]),
      "POST /api/v1/sessions/s1/files": () => jsonResponse(makeFile(), 201),
    });
    render(<Harness fetchFn={fetchFn} />);

    await userEvent.upload(screen.getByLabelText("Choose files"), new File(["x"], "cat.png"));

    expect(await screen.findByText("Uploaded")).toBeInTheDocument();
    expect(screen.getByTestId("count")).toHaveTextContent("1");
  });

  it("shows the server's reason when an upload is rejected", async () => {
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([]),
      "POST /api/v1/sessions/s1/files": () =>
        jsonResponse({ detail: "macro-enabled Office files are not allowed" }, 422),
    });
    render(<Harness fetchFn={fetchFn} />);

    await userEvent.upload(screen.getByLabelText("Choose files"), new File(["x"], "report.docx"));

    expect(await screen.findByText("macro-enabled Office files are not allowed")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("rejects only obviously wrong files before sending, and lets the server judge the rest", async () => {
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([]),
      "POST /api/v1/sessions/s1/files": () => jsonResponse(makeFile(), 201),
    });
    render(<Harness fetchFn={fetchFn} />);
    const input = screen.getByLabelText("Choose files");

    // Bypass the accept filter so the client-side check itself is exercised.
    await userEvent.upload(input, [new File(["#!/bin/sh"], "run.sh"), new File([], "empty.txt")], {
      applyAccept: false,
    });

    expect(await screen.findByText(/Unsupported file type ".sh"/)).toBeInTheDocument();
    expect(screen.getByText("File is empty.")).toBeInTheDocument();
    const posts = fetchFn.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts).toHaveLength(0);
  });

  it("can dismiss a finished upload", async () => {
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([]),
      "POST /api/v1/sessions/s1/files": () => jsonResponse(makeFile(), 201),
    });
    render(<Harness fetchFn={fetchFn} />);
    await userEvent.upload(screen.getByLabelText("Choose files"), new File(["x"], "cat.png"));

    await userEvent.click(await screen.findByRole("button", { name: "Dismiss cat.png" }));

    await waitFor(() => {
      expect(screen.queryByText("cat.png")).not.toBeInTheDocument();
    });
  });
});
