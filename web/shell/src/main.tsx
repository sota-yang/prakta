import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/index.css";
import { App } from "./App";

async function boot() {
  if (import.meta.env.VITE_PRAKTA_MOCK === "1") {
    const { startMock } = await import("./mock/browser");
    await startMock();
  }
  const root = document.getElementById("root");
  if (!root) {
    throw new Error("index.html has no #root element");
  }
  createRoot(root).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

void boot();
