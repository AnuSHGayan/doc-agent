import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { createApiClient } from "../api/client";
import type { Preview } from "../api/types";
import { jsonResponse, makeFile, makeVersion, mockFetch } from "../test/fixtures";
import { useFiles } from "./useFiles";

const BASE = "http://agent.test";
const doc = makeFile({
  id: "d1",
  name: "notes.md",
  kind: "text",
  versions: [makeVersion({ previewUrl: "/api/v1/sessions/s1/files/d1/versions/1/preview" })],
});
const preview: Preview = {
  fileId: "d1",
  version: 1,
  kind: "text",
  pageCount: 1,
  width: null,
  height: null,
  pages: [{ index: 0, title: "Part 1", text: "hello", truncated: false }],
};

describe("useFiles", () => {
  it("lists files and loads a text preview when one is selected", async () => {
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([doc]),
      "GET /api/v1/sessions/s1/files/d1/versions/1/preview": () => jsonResponse(preview),
    });
    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useFiles(api, "s1"));
    await waitFor(() => {
      expect(result.current.files).toHaveLength(1);
    });

    act(() => {
      result.current.select("d1", 1);
    });

    await waitFor(() => {
      expect(result.current.preview).toEqual({ status: "ready", preview });
    });
    expect(result.current.selectedFile?.id).toBe("d1");
    expect(result.current.selectedVersion?.version).toBe(1);
  });

  it("does not fetch a preview for images", async () => {
    const image = makeFile();
    const fetchFn = mockFetch({ "GET /api/v1/sessions/s1/files": () => jsonResponse([image]) });
    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useFiles(api, "s1"));
    await waitFor(() => {
      expect(result.current.files).toHaveLength(1);
    });

    act(() => {
      result.current.select("f1", 1);
    });

    expect(result.current.preview).toEqual({ status: "idle" });
    expect(fetchFn).toHaveBeenCalledOnce();
  });

  it("applies a new version created by the agent and selects it", async () => {
    const image = makeFile();
    const fetchFn = mockFetch({ "GET /api/v1/sessions/s1/files": () => jsonResponse([image]) });
    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useFiles(api, "s1"));
    await waitFor(() => {
      expect(result.current.files).toHaveLength(1);
    });
    const edited = makeFile({ versions: [makeVersion(), makeVersion({ version: 2, createdBy: "agent" })] });

    act(() => {
      result.current.applyFileVersion(edited);
    });

    expect(result.current.files).toEqual([edited]);
    expect(result.current.selection).toEqual({ fileId: "f1", version: 2 });
  });

  it("removes a deleted file and clears its selection", async () => {
    const image = makeFile();
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([image]),
      "DELETE /api/v1/sessions/s1/files/f1": () => new Response(null, { status: 204 }),
    });
    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useFiles(api, "s1"));
    await waitFor(() => {
      expect(result.current.files).toHaveLength(1);
    });
    act(() => {
      result.current.select("f1", 1);
    });

    await act(() => result.current.remove("f1"));

    expect(result.current.files).toEqual([]);
    expect(result.current.selection).toBeNull();
  });

  it("surfaces a failed delete", async () => {
    const fetchFn = mockFetch({
      "GET /api/v1/sessions/s1/files": () => jsonResponse([makeFile()]),
      "DELETE /api/v1/sessions/s1/files/f1": () => jsonResponse({ detail: "file f1 not found" }, 404),
    });
    const api = createApiClient(BASE, fetchFn);
    const { result } = renderHook(() => useFiles(api, "s1"));
    await waitFor(() => {
      expect(result.current.files).toHaveLength(1);
    });

    await act(() => result.current.remove("f1"));

    expect(result.current.filesError).toBe("file f1 not found");
  });
});
