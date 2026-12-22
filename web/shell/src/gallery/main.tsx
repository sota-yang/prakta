import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../styles/index.css";
import { ComponentsGallery } from "./ComponentsGallery";

// Dev-only primitive/component showcase (gallery.html). The full screens
// live in the app routes (#/set, #/plug, #/usage, #/doc/...).
const root = document.getElementById("gallery");
if (!root) throw new Error("gallery.html has no #gallery element");
createRoot(root).render(
  <StrictMode>
    <ComponentsGallery />
  </StrictMode>,
);
