import { createContext, useContext } from "react";

import type { ApiClient } from "./api/client";
import type { AppConfig } from "./config";

export interface AppServices {
  config: AppConfig;
  api: ApiClient;
}

export const AppContext = createContext<AppServices | null>(null);

/** Config and API client for the running app. */
export function useApp(): AppServices {
  const services = useContext(AppContext);
  if (!services) throw new Error("useApp must be used inside <AppContext.Provider>");
  return services;
}
