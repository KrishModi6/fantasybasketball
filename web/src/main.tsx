import "@fontsource-variable/geist";
import "@fontsource-variable/jetbrains-mono";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./styles.css";
import { App } from "./App";
import { ApiError } from "./lib/api";
import { setupDesktopChrome } from "./lib/desktop";

const queryClient = new QueryClient({
  defaultOptions: {
    // The desktop app's server is on this computer, so it answers offline too. By default every request would wait.
    mutations: { networkMode: "always" },
    queries: {
      networkMode: "always",
      staleTime: 60_000,
      refetchOnWindowFocus: false,
      retry: (n, err) => !(err instanceof ApiError && [401, 403, 404, 409, 422].includes(err.status)) && n < 2,
    },
  },
});

setupDesktopChrome();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
