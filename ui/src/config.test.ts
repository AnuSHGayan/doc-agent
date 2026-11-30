import { describe, expect, it, vi } from "vitest";

import { DEFAULT_CONFIG, loadConfig, parseConfig } from "./config";
import { jsonResponse } from "./test/fixtures";

describe("parseConfig", () => {
  it("trims trailing slashes and keeps provided values", () => {
    expect(
      parseConfig({
        agentApiUrl: "https://agent.example/ ",
        otelCollectorUrl: "https://otel.example//",
        traceUiUrl: "",
      }),
    ).toEqual({
      agentApiUrl: "https://agent.example",
      otelCollectorUrl: "https://otel.example",
      traceUiUrl: "",
    });
  });

  it("falls back to defaults for missing or wrong-typed fields", () => {
    expect(parseConfig({ agentApiUrl: 42 })).toEqual(DEFAULT_CONFIG);
    expect(parseConfig(null)).toEqual(DEFAULT_CONFIG);
  });
});

describe("loadConfig", () => {
  it("uses defaults when /config.json is unavailable", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);

    const config = await loadConfig(() => Promise.resolve(jsonResponse({}, 404)));

    expect(config).toEqual(DEFAULT_CONFIG);
    expect(warn).toHaveBeenCalledOnce();
  });
});
