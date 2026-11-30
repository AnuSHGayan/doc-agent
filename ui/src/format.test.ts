import { describe, expect, it } from "vitest";

import { ApiError } from "./api/client";
import { extensionOf, rejectReason } from "./files";
import { describeError, formatBytes, kindLabel, toolLabel } from "./format";

describe("format", () => {
  it("labels kinds and tools", () => {
    expect(kindLabel("xlsx")).toBe("Excel");
    expect(toolLabel("edit_image")).toBe("Editing image");
    expect(toolLabel("some_new_tool")).toBe("some new tool");
  });

  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.0 MB");
  });

  it("describes errors for users", () => {
    expect(describeError(new ApiError(415, "file type 'gif' is not supported", null))).toBe(
      "file type 'gif' is not supported",
    );
    expect(describeError(new TypeError("Failed to fetch"))).toMatch(/Could not reach the agent/);
    expect(describeError("weird")).toBe("Something went wrong.");
  });
});

describe("files", () => {
  it("finds extensions case-insensitively", () => {
    expect(extensionOf("Report.DOCX")).toBe("docx");
    expect(extensionOf("README")).toBe("");
  });

  it("accepts supported files and rejects obvious mistakes", () => {
    expect(rejectReason(new File(["x"], "a.png"))).toBeNull();
    expect(rejectReason(new File([], "a.png"))).toBe("File is empty.");
    expect(rejectReason(new File(["x"], "setup.exe"))).toMatch(/Unsupported file type ".exe"/);
  });
});
