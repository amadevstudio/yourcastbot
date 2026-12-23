import { create } from "zustand";
import { api } from "./api";
import type { Track } from "./player";

/**
 * Episodes kept in this browser, to listen with no network. The file goes from the show's host straight here; our
 * server only says where it is. The list and the files are in IndexedDB: a file there is a Blob on the disk, so all of
 * them are at hand (audioOf) without reading any.
 */
export interface Kept extends Track {
  size: number;
  at: number;
}

/** closed: its host does not let a page read the file; space: no room for it; network: it broke off */
export type Trouble = "closed" | "space" | "network";

export interface Loading {
  track: Track;
  done: number;
  size: number;
  trouble?: Trouble;
}

interface State {
  ready: boolean;
  kept: Record<string, Kept>;
  loading: Record<string, Loading>;
  room: number | null;
}

export const nameOf = (item: { showKey: string; episode: string }) => `${item.showKey}/${item.episode}`;
export const useDownloads = create<State>(() => ({ ready: false, kept: {}, loading: {}, room: null }));

const files = new Map<string, Blob>();
const stops = new Map<string, AbortController>();
const queue: Track[] = [];
let running = false;

// --- the store -------------------------------------------------------------------------------

let opened: Promise<IDBDatabase> | null = null;
function database(): Promise<IDBDatabase> {
  opened ??= new Promise((resolve, reject) => {
    const asked = indexedDB.open("yourcast", 1);
    asked.onupgradeneeded = () => {
      asked.result.createObjectStore("episodes");
      asked.result.createObjectStore("audio");
    };
    asked.onsuccess = () => resolve(asked.result);
    asked.onerror = () => reject(asked.error);
  });
  return opened;
}

async function write(run: (episodes: IDBObjectStore, audio: IDBObjectStore) => void): Promise<void> {
  const db = await database();
  await new Promise<void>((resolve, reject) => {
    const change = db.transaction(["episodes", "audio"], "readwrite");
    change.oncomplete = () => resolve();
    change.onerror = change.onabort = () => reject(change.error);
    run(change.objectStore("episodes"), change.objectStore("audio"));
  });
}

async function readAll<T>(store: "episodes" | "audio"): Promise<[string, T][]> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const from = db.transaction(store).objectStore(store);
    const [keys, values] = [from.getAllKeys(), from.getAll()];
    values.onsuccess = () => resolve(keys.result.map((key, index) => [String(key), values.result[index] as T]));
    values.onerror = () => reject(values.error);
  });
}

async function readFile(name: string): Promise<Blob | undefined> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const asked = db.transaction("audio").objectStore("audio").get(name);
    asked.onsuccess = () => resolve(asked.result as Blob | undefined);
    asked.onerror = () => reject(asked.error);
  });
}

async function measure() {
  const about = await navigator.storage?.estimate?.().catch(() => null);
  const room = about?.quota === undefined ? null : Math.max(0, about.quota - (about.usage ?? 0));
  useDownloads.setState({ room });
  return room;
}

/** What is kept here, read once at the start. A browser without a store (a private window) has none. */
export async function openDownloads() {
  try {
    const [episodes, audio] = await Promise.all([readAll<Kept>("episodes"), readAll<Blob>("audio")]);
    for (const [name, file] of audio) files.set(name, file);
    useDownloads.setState({ kept: Object.fromEntries(episodes.filter(([name]) => files.has(name))) });
    await measure();
  } catch {
    /* nothing kept, nothing can be */
  }
  useDownloads.setState({ ready: true });
}

/** The kept file, at once: a player must start inside the tap. */
export const audioOf = (track: Track): Blob | undefined => files.get(nameOf(track));

// --- keeping ------------------------------------------------------------------------------------

const PIECE = 8 * 1024 * 1024;

class Refused extends Error {
  constructor(readonly trouble: Trouble) {
    super(trouble);
  }
}

async function open(track: Track, signal: AbortSignal): Promise<Response> {
  // the address in the feed first: the show counts its listener. A tracker on the way may forbid a page to follow it
  const direct = await fetch(track.audio.replace(/^http:/, "https:"), { signal }).catch(() => null);
  if (direct?.ok) return direct;
  signal.throwIfAborted();
  const found = await api.fileAddress(track.showKey, track.episode).catch(() => null);
  if (!found) throw new Refused("network");
  if (!found.readable) throw new Refused("closed");
  const answer = await fetch(found.url, { signal }).catch(() => null);
  if (!answer?.ok) throw new Refused("closed");
  return answer;
}

const show = (name: string, change: Partial<Loading>) =>
  useDownloads.setState(({ loading }) => (loading[name] ? { loading: { ...loading, [name]: { ...loading[name], ...change } } } : {}));

async function fetchFile(track: Track, signal: AbortSignal): Promise<Blob> {
  const name = nameOf(track);
  const answer = await open(track, signal);
  const size = Number(answer.headers.get("Content-Length")) || 0;
  const room = await measure();
  if (room !== null && size > room) throw new Refused("space");
  show(name, { size });
  const reader = answer.body!.getReader();
  // pieces go into a Blob as they come: a browser may put it on the disk, a list of arrays stays in the memory
  let file = new Blob([], { type: "audio/mpeg" });
  let held: Uint8Array<ArrayBuffer>[] = [];
  let [heldSize, done, said] = [0, 0, 0];
  for (;;) {
    const { value, done: over } = await reader.read();
    if (value) {
      held.push(value);
      heldSize += value.length;
      done += value.length;
    }
    if (over || heldSize > PIECE) {
      file = new Blob([file, ...held], { type: answer.headers.get("Content-Type") ?? "audio/mpeg" });
      [held, heldSize] = [[], 0];
    }
    if (over) break;
    if (Date.now() - said > 250) {
      said = Date.now();
      show(name, { done });
    }
  }
  if (!done || (size && done < size)) throw new Refused("network");
  return file;
}

async function work() {
  if (running) return;
  running = true;
  for (let track = queue.shift(); track; track = queue.shift()) {
    const name = nameOf(track);
    const stop = new AbortController();
    stops.set(name, stop);
    try {
      const file = await fetchFile(track, stop.signal);
      const kept: Kept = { ...track, size: file.size, at: Date.now() };
      await write((episodes, audio) => {
        episodes.put(kept, name);
        audio.put(file, name);
      }).catch(() => {
        throw new Refused("space");
      });
      // the stored copy, not the one in the memory
      files.set(name, (await readFile(name)) ?? file);
      useDownloads.setState(({ kept: all, loading }) => ({ kept: { ...all, [name]: kept }, loading: without(loading, name) }));
      void measure();
    } catch (error) {
      if (stop.signal.aborted) useDownloads.setState(({ loading }) => ({ loading: without(loading, name) }));
      else show(name, { trouble: error instanceof Refused ? error.trouble : "network" });
    }
    stops.delete(name);
  }
  running = false;
}

function without<T>(all: Record<string, T>, name: string): Record<string, T> {
  return Object.fromEntries(Object.entries(all).filter(([key]) => key !== name));
}

/** How many episodes take a place under the plan's limit: kept, or on their way. One that broke off takes none. */
export const taken = ({ kept, loading }: Pick<State, "kept" | "loading">) =>
  new Set([...Object.keys(kept), ...Object.keys(loading).filter((name) => !loading[name].trouble)]).size;

/**
 * How many episodes may be kept here at once, null: any, 0: there are no downloads. On the site it is the plan's number
 * (the admin's page "Tariffs": web_downloads). Inside Telegram none: without a network its button does not open the app,
 * and an episode sent to the chat plays in Telegram's own player.
 */
export const keepLimit = (plan: number | null | undefined, miniApp: boolean): number | null => (miniApp ? 0 : (plan ?? null));

export const downloads = {
  /** One at a time, in the order asked. `limit`: how many may be kept at once, null: any. False: no place left. */
  keep(track: Track, limit: number | null): boolean {
    const name = nameOf(track);
    const { kept, loading } = useDownloads.getState();
    if (kept[name] || (loading[name] && !loading[name].trouble)) return true;
    if (limit !== null && taken({ kept, loading }) >= limit) return false;
    // the browser is asked not to throw it away when it needs room; it may say no
    void navigator.storage?.persist?.().catch(() => false);
    useDownloads.setState({ loading: { ...loading, [name]: { track, done: 0, size: 0 } } });
    queue.push(track);
    void work();
    return true;
  },
  /** Stops one that is coming, or forgets one that could not. */
  cancel(name: string) {
    const waiting = queue.findIndex((track) => nameOf(track) === name);
    if (waiting >= 0) queue.splice(waiting, 1);
    stops.get(name)?.abort();
    useDownloads.setState(({ loading }) => ({ loading: without(loading, name) }));
  },
  async remove(names: string[]) {
    await write((episodes, audio) => {
      for (const name of names) {
        episodes.delete(name);
        audio.delete(name);
      }
    });
    for (const name of names) files.delete(name);
    useDownloads.setState(({ kept }) => ({ kept: names.reduce(without, kept) as Record<string, Kept> }));
    void measure();
  },
};
