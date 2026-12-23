import { useEffect, useSyncExternalStore } from "react";
import { useUi } from "./session";
import { darkScheme, paintTelegram } from "./telegram";

const device = matchMedia("(prefers-color-scheme: dark)");
const watch = (changed: () => void) => {
  device.addEventListener("change", changed);
  const off = darkScheme.sub(changed);
  return () => {
    device.removeEventListener("change", changed);
    off();
  };
};

/** The theme chosen; "system" is Telegram's own inside Telegram, the device's in a browser. */
export function useDark(): boolean {
  const theme = useUi((state) => state.theme);
  const system = useSyncExternalStore(watch, () => darkScheme.get() ?? device.matches);
  const dark = theme === "dark" || (theme === "system" && system);
  useEffect(() => paint(dark), [dark]);
  return dark;
}

/** The page and what stands around it: the phone's status bar, Telegram's header and bottom bar, in the paper's colour. */
export function paint(dark = useUi.getState().theme === "dark" || (useUi.getState().theme === "system" && device.matches)) {
  const root = document.documentElement;
  root.dataset.theme = dark ? "dark" : "light";
  // the build shortens white to three digits, Telegram reads six
  const paper = getComputedStyle(root).getPropertyValue("--paper").trim().replace(/^#(.)(.)(.)$/, "#$1$1$2$2$3$3");
  let bar = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (!bar) {
    bar = document.createElement("meta");
    bar.name = "theme-color";
    document.head.append(bar);
  }
  bar.content = paper;
  paintTelegram(paper);
}
