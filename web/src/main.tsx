import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { begin } from "./lib/session";
import { paint } from "./lib/theme";
import "./styles/index.css";

// Telegram for Android says in its User-Agent how strong the phone is
if (/Telegram-Android.*; LOW\)/.test(navigator.userAgent)) document.documentElement.dataset.calm = "";
paint(); // before the wait below: a dark phone never sees a white page
// who is here first: the screens never flash as a guest's, and Telegram's launch parameters are read before the
// router moves the address
void begin().finally(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
});
