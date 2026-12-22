import { useSyncExternalStore } from "react";

/** The page kept for a day without a network (public/sw.js), its own files with it. */
export async function keepPage() {
  if (!("serviceWorker" in navigator) || import.meta.env.DEV) return;
  try {
    await navigator.serviceWorker.register(new URL("sw.js", document.baseURI));
    const { active } = await navigator.serviceWorker.ready;
    const files = performance.getEntriesByType("resource").map((entry) => entry.name);
    active?.postMessage([new URL("./", document.baseURI).href, ...files.filter((url) => url.includes("/assets/"))]);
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
