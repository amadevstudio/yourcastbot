import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { begin } from "./lib/session";
import "./styles/index.css";

// who is here first: the screens never flash as a guest's, and Telegram's launch parameters are read before the
// router moves the address
void begin().finally(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
});
