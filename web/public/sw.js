// The page itself without a network: so that episodes kept in the browser (src/lib/downloads.ts) can be opened. Our own
// files only: never the API, never a show's host.
const CACHE = "yourcast-1";
const MOST = 60; // files of older builds go, the oldest first
const base = new URL("./", self.location.href);

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

async function keep(request, answer) {
  if (!answer.ok) return;
  const cache = await caches.open(CACHE);
  await cache.put(request, answer);
  const kept = await cache.keys();
  await Promise.all(kept.slice(0, Math.max(0, kept.length - MOST)).map((old) => cache.delete(old)));
}

/** The page is one for every address of the app; the network's is newer. */
async function page(request) {
  try {
    const answer = await fetch(request);
    if (answer.ok) await keep(base.href, answer.clone());
    return answer;
  } catch {
    return (await caches.match(base.href)) ?? Response.error();
  }
}

async function file(request) {
  const kept = await caches.match(request);
  if (kept) return kept;
  const answer = await fetch(request);
  await keep(request, answer.clone());
  return answer;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || !url.href.startsWith(base.href)) return;
  const path = url.pathname.slice(base.pathname.length);
  if (path.startsWith("api/")) return;
  if (request.mode === "navigate") event.respondWith(page(request));
  else if (path.startsWith("assets/")) event.respondWith(file(request)); // hashed names: never stale
});

// the files of the visit that brought this worker were fetched before it was there
self.addEventListener("message", (event) => {
  if (!Array.isArray(event.data)) return;
  const own = event.data.filter((url) => typeof url === "string" && url.startsWith(base.href));
  event.waitUntil(Promise.all(own.map((url) => fetch(url).then((answer) => keep(url, answer)).catch(() => {}))));
});
