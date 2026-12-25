import type { Query, QueryClient } from "@tanstack/react-query";
import {
  persistQueryClientRestore,
  persistQueryClientSave,
  type PersistedClient,
  type Persister,
} from "@tanstack/react-query-persist-client";
import { createStore, del, get, set, type UseStore } from "idb-keyval";
import type { AiState } from "./api";
import { nameOf, useDownloads } from "./downloads";

/**
 * What the server answered, kept in this browser: the app opens with it at once, and without a network. Every answer is
 * asked for again when there is one. The page itself is kept by public/sw.js.
 */
const KINDS = ["me", "settings", "popular", "library", "progress", "show", "episodes", "episode", "ai", "transcript", "genres", "top", "advice", "similar"];
/** The same for everyone: not taken away with the person who leaves. */
const EVERYONES = ["me", "settings", "popular", "search", "genres", "top"];
const DAY = 24 * 60 * 60_000;
const MOST_DAYS = 60;
export const MOST = 200;
const MOST_PAGES = 3; // of a long list: each is asked for again when the list is opened
const PAUSE = 1000;

export const isPersonal = ({ queryKey }: Pick<Query, "queryKey">) => !EVERYONES.includes(String(queryKey[0]));

function isKept({ queryKey: [kind, , words], state: { data } }: Query): boolean {
  if (data === undefined || !KINDS.includes(String(kind))) return false;
  if (kind === "episodes") return words === ""; // not what was looked for in a show
  if (kind === "ai") return ![(data as AiState).summary_state, (data as AiState).transcript_state].includes("working");
  return true;
}

type Entry = PersistedClient["clientState"]["queries"][number];

/** The newest answers; those of the person and of the downloaded episodes always. */
export function chosen(entries: Entry[], downloaded: Record<string, unknown>): Entry[] {
  const first = ({ queryKey: [kind, show, episode] }: Entry) =>
    ["me", "settings", "library", "progress"].includes(String(kind)) ||
    (kind === "episode" && nameOf({ showKey: String(show), episode: String(episode) }) in downloaded);
  return [...entries]
    .sort((one, other) => Number(first(other)) - Number(first(one)) || other.state.dataUpdatedAt - one.state.dataUpdatedAt)
    .slice(0, Math.max(MOST, entries.filter(first).length))
    .map((entry) => {
      const data = entry.state.data as { pages?: unknown[]; pageParams?: unknown[] };
      const long = Array.isArray(data?.pages) && Array.isArray(data.pageParams);
      return {
        ...entry,
        state: {
          ...entry.state,
          status: "success", // the last try may have failed: what is kept is what came before it
          error: null,
          data: long ? { pages: data.pages!.slice(0, MOST_PAGES), pageParams: data.pageParams!.slice(0, MOST_PAGES) } : data,
        },
      };
    });
}

let store: UseStore | null = null;
const place = () => (store ??= createStore("yourcast-saved", "answers"));
const persister: Persister = {
  persistClient: (client) =>
    set(
      "answers",
      { ...client, clientState: { mutations: [], queries: chosen(client.clientState.queries, useDownloads.getState().kept) } },
      place(),
    ),
  restoreClient: () => get<PersistedClient>("answers", place()),
  removeClient: () => del("answers", place()),
};

/**
 * Puts the kept answers back and keeps the new ones from now on. `person`: whose they are, where the app knows it before
 * the server says (two Telegram accounts of one phone share this store). Another person's, and those of another version
 * of the API, are thrown away.
 */
export async function openSaved(queries: QueryClient, person: string) {
  // what leaves the memory leaves the store: these stay for as long as the app is open
  for (const kind of KINDS) queries.setQueryDefaults([kind], { gcTime: Infinity });
  const options = { queryClient: queries, persister, buster: `${__API_VERSION__} ${person}` };
  try {
    await persistQueryClientRestore({ ...options, maxAge: MOST_DAYS * DAY });
  } catch {
    return; // no store here (a private window): the app needs the network, as before
  }
  void queries.invalidateQueries({ refetchType: "none" }); // shown at once, asked for again
  let timer: ReturnType<typeof setTimeout> | undefined;
  const save = () => {
    clearTimeout(timer);
    timer = undefined;
    void persistQueryClientSave({ ...options, dehydrateOptions: { shouldDehydrateQuery: isKept } }).catch(() => {});
  };
  queries.getQueryCache().subscribe((event) => {
    if (event.type === "updated" && ["success", "setState"].includes(event.action.type)) timer ??= setTimeout(save, PAUSE);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden" && timer) save();
  });
}

/** The person left: what they saw is not in this browser any more. What is everyone's is kept again at the next answer. */
export const forgetSaved = () => del("answers", place()).catch(() => {});
