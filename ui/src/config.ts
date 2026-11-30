/** Runtime configuration, served as `/config.json` so one build works in every environment. */

export interface AppConfig {
  /** Agent API base URL, e.g. `http://localhost:8000`. */
  agentApiUrl: string;
  /** OTLP/HTTP collector base URL. Empty disables browser tracing. */
  otelCollectorUrl: string;
  /** Trace viewer base URL; links are `<url>/trace/<trace id>`. Empty hides trace links. */
  traceUiUrl: string;
}

export const DEFAULT_CONFIG: AppConfig = {
  agentApiUrl: "http://localhost:8000",
  otelCollectorUrl: "",
  traceUiUrl: "",
};

const trimSlash = (value: string): string => value.trim().replace(/\/+$/, "");

function readString(source: Record<string, unknown>, key: keyof AppConfig): string {
  const value = source[key];
  return typeof value === "string" ? trimSlash(value) : DEFAULT_CONFIG[key];
}

/** Normalise an untrusted config object, falling back to defaults per field. */
export function parseConfig(raw: unknown): AppConfig {
  if (typeof raw !== "object" || raw === null) return DEFAULT_CONFIG;
  const source = raw as Record<string, unknown>;
  return {
    agentApiUrl: readString(source, "agentApiUrl") || DEFAULT_CONFIG.agentApiUrl,
    otelCollectorUrl: readString(source, "otelCollectorUrl"),
    traceUiUrl: readString(source, "traceUiUrl"),
  };
}

/** Fetch `/config.json`. Falls back to defaults (with a warning) if it cannot be loaded. */
export async function loadConfig(
  fetchFn: (input: string, init?: RequestInit) => Promise<Response> = (input, init) =>
    globalThis.fetch(input, init),
): Promise<AppConfig> {
  try {
    const response = await fetchFn("/config.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return parseConfig(await response.json());
  } catch (error) {
    console.warn("Could not load /config.json; using defaults", error);
    return DEFAULT_CONFIG;
  }
}
