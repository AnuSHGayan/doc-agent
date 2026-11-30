import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { createApiClient } from "./api/client";
import { App } from "./App";
import { AppContext } from "./appContext";
import { loadConfig } from "./config";
import { initTelemetry } from "./telemetry";
import "./styles.css";

async function bootstrap(): Promise<void> {
  const root = document.getElementById("root");
  if (!root) throw new Error("Missing #root element");
  const config = await loadConfig();
  try {
    initTelemetry(config);
  } catch (error) {
    // Tracing must never stop the app from loading.
    console.error("Tracing setup failed; continuing without it", error);
  }
  const services = { config, api: createApiClient(config.agentApiUrl) };
  createRoot(root).render(
    <StrictMode>
      <AppContext.Provider value={services}>
        <App />
      </AppContext.Provider>
    </StrictMode>,
  );
}

bootstrap().catch((error: unknown) => {
  console.error("Failed to start the app", error);
});
