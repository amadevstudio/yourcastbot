import { QueryCache, QueryClient, queryOptions, useQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { pickLanguage } from "@/i18n";
import { api, ApiError, setToken, type EpisodePage, type Language, type Listening, type Me } from "./api";
import { downloads, keepLimit, openDownloads, useDownloads } from "./downloads";
import { isOnline, keepPage, whenBack } from "./offline";
import { onPlaceSaved, player, setListener, type Place, type Track } from "./player";
import { forgetSaved, isPersonal, openSaved } from "./saved";
import { inTelegram, miniSession, savedTheme, startTelegram, type Launch, type Theme } from "./telegram";
import { local } from "./utils";

const PATIENCE = 1500;

export const queries = new QueryClient({
  queryCache: new QueryCache({
    // a network that is gone leaves the last answer on the screen; what the server says is not there goes
    onError: (error, query) => {
      if (error instanceof ApiError && [404, 422].includes(error.status)) query.setState({ data: undefined });
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      networkMode: "always", // without a network a screen says so at once instead of waiting for it
      // what the server has answered for sure is not asked again
      retry: (times, error) =>
        times < 2 && isOnline() && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
    },
    mutations: { networkMode: "always" }, // an episode sent without a network must not go out hours later
  },
});

interface Ui {
  language: Language;
  theme: Theme;
  signInOpen: boolean;
  keepLimitOpen: boolean;
}

export const useUi = create<Ui>(() => ({
  language: pickLanguage([local.get<string | null>("lang", null), ...navigator.languages]),
  theme: savedTheme(),
  signInOpen: false,
  keepLimitOpen: false,
}));

export const askSignIn = (signInOpen = true) => useUi.setState({ signInOpen });

/** Keeps an episode here, or says why not. A plan may have just been paid for: before a refusal it is asked for anew. */
export async function keepHere(track: Track) {
  const limit = () => keepLimit(queries.getQueryData<Me>(["me"])?.downloads, inTelegram);
  // its page too: it is opened from the downloads without a network
  void queries.prefetchQuery({
    queryKey: ["episode", track.showKey, track.episode],
    queryFn: () => api.episode(track.showKey, track.episode),
  });
  if (downloads.keep(track, limit())) return;
  await queries.fetchQuery({ queryKey: ["me"], queryFn: askMe, staleTime: 0 }).catch(() => null);
  if (!downloads.keep(track, limit())) useUi.setState({ keepLimitOpen: true });
}

export function setTheme(theme: Theme) {
  local.set("theme", theme);
  useUi.setState({ theme });
}

export function setLanguage(language: Language) {
  local.set("lang", language);
  useUi.setState({ language });
  if (queries.getQueryData<Me>(["me"])?.signed_in) void api.setLanguage(language).catch(() => {});
}

/** The server said who is here. Somebody else than before: nothing of the last one stays. */
function greet(me: Me): Me {
  const before = queries.getQueryData<Me>(["me"]);
  const who = ({ signed_in, name, identities }: Me) => JSON.stringify([signed_in, signed_in && name, identities]);
  if (before && who(before) !== who(me)) {
    void forgetSaved();
    queries.setQueryData(["me"], me); // first: what is asked for anew asks as this person
    void queries.resetQueries({ predicate: isPersonal });
  }
  return me;
}
const askMe = async () => greet(await api.me());

/** Refused by the server, not lost on the way: only this says that a person is not signed in. */
const refused = (error: unknown) => {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 429) return null;
  throw error;
};

/** Who is here: a Mini App by Telegram's word, a browser by its cookie. Fails when the server cannot be asked. */
async function meet(launch: Launch): Promise<void> {
  const known = queries.getQueryData<Me>(["me"])?.signed_in === true; // what was heard without a network is theirs
  let me: Me | null = null;
  if (inTelegram) {
    setToken(miniSession.get());
    if (miniSession.get()) me = await api.me().catch(refused);
    if (!me?.signed_in && launch.initData) {
      setToken(null);
      const session = await api.signInMiniApp(launch.initData).catch(refused);
      if (session) {
        setToken(session.token);
        miniSession.set(session.token);
        me = session.me;
      }
    }
  }
  me = greet(me ?? (await api.me()));
  queries.setQueryData(["me"], me);
  useUi.setState({ language: languageFor(me, launch) });
  if (await setListener(me.signed_in, known)) void queries.invalidateQueries({ predicate: isPersonal }); // places given to the account
}

const languageFor = (me: Me | undefined, launch: Launch) =>
  pickLanguage([me?.lang, local.get<string | null>("lang", null), launch.language, ...navigator.languages]);

const ASK_AGAIN = 15_000;
let meeting: Promise<boolean> | null = null;

/** Whether the server has said who is here. If not it is asked again: after a while, or when the network is back. */
function meetSoon(launch: Launch): Promise<boolean> {
  meeting ??= meet(launch)
    .then(() => true)
    .catch(() => {
      if (isOnline()) setTimeout(() => void meetAnew(launch), ASK_AGAIN);
      return false;
    })
    .finally(() => {
      meeting = null;
    });
  return meeting;
}

/** The screen is open already: once the person is known, all that is on it is asked for again. */
async function meetAnew(launch: Launch) {
  if (await meetSoon(launch)) await queries.invalidateQueries();
}

/** Where the person stopped, by the answers kept here: the later of the two that tell it. */
export function knownPlace({ showKey, episode }: Pick<Track, "showKey" | "episode">): Place | undefined {
  const page = queries.getQueryState<EpisodePage>(["episode", showKey, episode]);
  const list = queries.getQueryState<Listening[]>(["progress"]);
  const listed = list?.data?.find((item) => item.show_key === showKey && item.episode === episode);
  if (listed && list!.dataUpdatedAt > (page?.dataUpdatedAt ?? 0)) return { ...listed, done: false };
  return page?.data?.progress ?? (listed && { ...listed, done: false });
}

function learnPlace(track: Track, place: Place) {
  queries.setQueryData<EpisodePage>(["episode", track.showKey, track.episode], (page) => page && { ...page, progress: place });
  queries.setQueryData<Listening[]>(["progress"], (list) => {
    if (!list) return list;
    const { showKey: show_key, episode, title, showTitle: show_title, image, audio } = track;
    const rest = list.filter((item) => item.show_key !== show_key || item.episode !== episode);
    const { position, duration, done } = place;
    return done ? rest : [{ show_key, episode, title, show_title, image, audio, position, duration }, ...rest];
  });
}

/**
 * Before the first screen. A person known from the last time sees the kept answers at once, while the server is asked;
 * in Telegram the server signs them in first, but a bad network is not waited for long.
 */
export async function begin() {
  const launch = await startTelegram();
  await Promise.all([openSaved(queries, launch.person), openDownloads()]);
  onPlaceSaved(learnPlace);
  const before = queries.getQueryData<Me>(["me"]);
  const met = meetSoon(launch);
  if (before) {
    queries.setQueryData(["me"], before); // not asked for a second time by the first screen
    useUi.setState({ language: languageFor(before, launch) });
    if (inTelegram || !before.signed_in) {
      const late = new Promise((done) => setTimeout(done, PATIENCE, "late"));
      if ((await Promise.race([met, late])) === "late") void meetAnew(launch);
    }
  } else {
    useUi.setState({ language: languageFor(undefined, launch) });
    await met;
  }
  void met.then(() => player.restore(knownPlace));
  void keepPage();
  whenBack(() => void meetAnew(launch));
}

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: askMe, staleTime: 5 * 60_000 });
export const useKeepLimit = () => keepLimit(useMe().data?.downloads, inTelegram);
/** Whether downloads are a part of the app here. What was kept before they were not is still played and deleted. */
export function useKeeps(): boolean {
  const some = useDownloads(({ kept, loading }) => Object.keys(kept).length + Object.keys(loading).length > 0);
  return useKeepLimit() !== 0 || some;
}
export const settingsQuery = queryOptions({ queryKey: ["settings"], queryFn: api.settings, staleTime: Infinity });
export const useSettings = () => useQuery(settingsQuery);

export async function signOut(leave: () => Promise<void>) {
  await leave();
  setToken(null);
  miniSession.set(null);
  player.forget();
  await setListener(false);
  queries.setQueryData<Me>(["me"], { signed_in: false, name: "", identities: {}, chat: false, downloads: null });
  void queries.invalidateQueries({ queryKey: ["me"] }); // what a guest may keep
  // all that was read as this person; not `me` and the like, which the open screen watches
  queries.removeQueries({ predicate: isPersonal });
  await forgetSaved();
}
