import "@fontsource-variable/ibm-plex-sans/wght.css";
import "@fontsource/atkinson-hyperlegible/400.css";
import "@fontsource/atkinson-hyperlegible/700.css";
import "@fontsource/ibm-plex-mono/400.css";
import "./base.css";
import "./app.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import { Shell } from "./Shell";
import { DisplaySettings } from "./pages/DisplaySettings";
import { Outbox } from "./pages/Outbox";
import { RunPage, Runs } from "./pages/Runs";
import { Start } from "./pages/Start";
import { Waiting } from "./pages/Waiting";
import { Missing } from "./ui";

const client = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 2000 } } });
const root = document.getElementById("root");
if (!root) throw new Error("The page is missing its root element");

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <Routes>
          <Route element={<Shell />}>
            <Route index element={<Waiting />} />
            <Route path="start" element={<Start />} />
            <Route path="runs" element={<Runs />} />
            <Route path="runs/:id" element={<RunPage />} />
            <Route path="outbox" element={<Outbox />} />
            <Route path="display" element={<DisplaySettings />} />
            <Route path="*" element={<Missing />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
