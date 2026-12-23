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

const subscribe = (changed: () => void) => {
  window.addEventListener("online", changed);
  window.addEventListener("offline", changed);
  return () => {
    window.removeEventListener("online", changed);
    window.removeEventListener("offline", changed);
  };
};
export const useOnline = () => useSyncExternalStore(subscribe, () => navigator.onLine);
