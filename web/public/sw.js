// The app without a network, or on a bad one: the page with its files, and the covers it has shown. Never the API: what
// the server answered is kept by the page (src/lib/saved.ts), as the episodes are (src/lib/downloads.ts).
const PAGE = "yourcast-1";
const COVERS = "yourcast-covers-1";
const MOST_FILES = 60; // files of older builds go, the oldest first
const MOST_COVERS = 300;
const BIGGEST_COVER = 2 * 1024 * 1024;
const PATIENCE = 2500; // a network slower than this is no network: the kept page opens
const base = new URL("./", self.location.href);

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => ![PAGE, COVERS].includes(name)).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

async function keep(name, request, answer, most) {
  const cache = await caches.open(name);
  await cache.put(request, answer);
  const kept = await cache.keys();
  await Promise.all(kept.slice(0, Math.max(0, kept.length - most)).map((old) => cache.delete(old)));
}

async function get(request) {
  const answer = await fetch(request);
  if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
  return answer;
}

/** A file of a build: its name has its hash, so it is never stale. */
async function file(request) {
  const kept = await caches.match(request);
  if (kept) return kept;
  const answer = await get(request);
  await keep(PAGE, request, answer.clone(), MOST_FILES);
  return answer;
}

/** The page is one for every address of the app. It is kept after its own files: a page without them opens nothing. */
async function keepPage() {
  const answer = await get(base.href);
  const names = [...(await answer.clone().text()).matchAll(/"(?:\.\/)?(assets\/[^"]+)"/g)].map(([, name]) => name);
  await Promise.all(names.map((name) => file(new URL(name, base).href)));
  for (const name of ["icon.png", "manifest.webmanifest"]) {
    const url = new URL(name, base).href;
    await keep(PAGE, url, await get(url), MOST_FILES);
  }
  await keep(PAGE, base.href, answer, MOST_FILES);
}

/** The network's page is newer, so it is waited for, but not for long. */
async function page(event) {
  const asked = fetch(event.request);
  event.waitUntil(asked.then((answer) => answer.ok && keepPage()).catch(() => {}));
  const kept = () => caches.match(base.href);
  try {
    const first = await Promise.race([asked, new Promise((done) => setTimeout(done, PATIENCE)).then(kept)]);
    const answer = first ?? (await asked);
    return answer.status >= 500 ? ((await kept()) ?? answer) : answer; // the server is being restarted
  } catch {
    return (await kept()) ?? Response.error();
  }
}

const closed = new Set(); // hosts that do not let a page read their pictures: shown, never kept

async function freshCover(url) {
  const { host } = new URL(url);
  if (closed.has(host)) return null;
  const answer = await fetch(url, { credentials: "omit", referrerPolicy: "no-referrer" }).catch(() => null);
  if (answer?.ok) return answer;
  if (navigator.onLine) closed.add(host);
  return null;
}

async function keepCover(url, answer) {
  if (Number(answer.headers.get("Content-Length")) <= BIGGEST_COVER) await keep(COVERS, url, answer, MOST_COVERS);
}

/** The kept cover at once, and the show's newer one for the next time. */
async function cover(event) {
  const { url } = event.request;
  const kept = await caches.match(url, { cacheName: COVERS, ignoreVary: true });
  const fresh = freshCover(url);
  event.waitUntil(fresh.then((answer) => answer && keepCover(url, answer.clone())).catch(() => {}));
  return kept ?? (await fresh) ?? fetch(event.request);
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET") return;
  if (url.origin !== base.origin) {
    if (request.destination === "image" && url.protocol === "https:") event.respondWith(cover(event));
    return;
  }
  if (!url.href.startsWith(base.href)) return;
  const path = url.pathname.slice(base.pathname.length);
  if (path.startsWith("api/")) return;
  if (request.mode === "navigate") event.respondWith(page(event));
  else if (path.startsWith("assets/")) event.respondWith(file(request));
  else if (path !== "sw.js") event.respondWith(fetch(request).catch(async () => (await caches.match(request)) ?? Response.error()));
});

// the files of the visit that brought this worker were fetched before it was there
self.addEventListener("message", (event) => {
  if (!Array.isArray(event.data)) return;
  const files = event.data.filter((url) => typeof url === "string" && url.startsWith(new URL("assets/", base).href));
  event.waitUntil(Promise.all([keepPage(), ...files.map(file)].map((kept) => kept.catch(() => {}))));
});
