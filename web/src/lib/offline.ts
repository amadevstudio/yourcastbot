import { useSyncExternalStore } from "react";

/** The page kept for a day without a network, its own files and the covers with it (public/sw.js). */
export async function keepPage() {
  if (!("serviceWorker" in navigator) || import.meta.env.DEV) return;
  const opened = navigator.serviceWorker.controller; // by the worker itself: it has seen every file of this visit
  try {
    await navigator.serviceWorker.register(new URL("sw.js", document.baseURI));
    if (opened) return;
    const { active } = await navigator.serviceWorker.ready;
    const files = performance.getEntriesByType("resource").map((entry) => entry.name);
    active?.postMessage(files.filter((url) => url.includes("/assets/")));
  } catch {
    /* a window that has no workers: the app needs the network, as before */
  }
}

/**
 * Whether there is a network. The browser's word that there is none is only a reason to ask: Telegram's on Android said
 * so for a minute while the server answered every request. Our server's answer says there is one, whatever the browser
 * thinks; a request that failed says there is none only when the browser agrees.
 */
const ANSWER_IN = 4000;
const ASK_AGAIN = 5000;
let online = navigator.onLine !== false;
let asking: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();

function say(now: boolean) {
  clearTimeout(asking);
  if (!now) asking = setTimeout(() => void ask(), ASK_AGAIN); // the browser may never say that it is back
  if (now === online) return;
  online = now;
  for (const changed of [...listeners]) changed();
}

/** Every request to our server tells how it went. */
export const heardOf = (answered: boolean) => say(answered || navigator.onLine !== false);

async function ask() {
  try {
    await fetch(new URL("api/settings", document.baseURI), { cache: "no-store", signal: AbortSignal.timeout(ANSWER_IN) });
    heardOf(true);
  } catch {
    heardOf(false);
  }
}

window.addEventListener("offline", () => void ask());
window.addEventListener("online", () => say(true));
if (!online) say(false);

const subscribe = (changed: () => void) => {
  listeners.add(changed);
  return () => void listeners.delete(changed);
};
export const isOnline = () => online;
export const useOnline = () => useSyncExternalStore(subscribe, isOnline);
/** Runs each time the network is back. */
export const whenBack = (run: () => void) => subscribe(() => online && run());
