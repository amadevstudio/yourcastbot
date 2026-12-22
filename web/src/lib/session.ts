import { QueryClient, useQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { pickLanguage } from "@/i18n";
import { api, ApiError, setToken, type Language, type Me } from "./api";
import { openDownloads } from "./downloads";
import { keepPage } from "./offline";
import { player, setListener } from "./player";
import { inTelegram, miniSession, savedTheme, startTelegram, type Theme } from "./telegram";
import { local } from "./utils";

export const queries = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      // what the server has answered for sure is not asked again
      retry: (times, error) => times < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
    },
  },
});

interface Ui {
  language: Language;
  theme: Theme;
  signInOpen: boolean;
}

export const useUi = create<Ui>(() => ({
  language: pickLanguage([local.get<string | null>("lang", null), ...navigator.languages]),
  theme: savedTheme(),
  signInOpen: false,
}));

export const askSignIn = (signInOpen = true) => useUi.setState({ signInOpen });

export function setTheme(theme: Theme) {
  local.set("theme", theme);
  useUi.setState({ theme });
}

export function setLanguage(language: Language) {
  local.set("lang", language);
  useUi.setState({ language });
  if (queries.getQueryData<Me>(["me"])?.signed_in) void api.setLanguage(language).catch(() => {});
}

/** Who is here, before the first screen: a Mini App by Telegram's word, a browser by its cookie. */
export async function begin() {
  const launch = await startTelegram();
  let me: Me | null = null;
  if (inTelegram) {
    setToken(miniSession.get());
    if (miniSession.get()) me = await api.me().catch(() => null);
    if (!me?.signed_in && launch.initData) {
      setToken(null);
      const session = await api.signInMiniApp(launch.initData).catch(() => null);
      if (session) {
        setToken(session.token);
        miniSession.set(session.token);
        me = session.me;
      }
    }
  }
  me ??= await api.me().catch(() => null);
  if (me) queries.setQueryData(["me"], me);
  const language = pickLanguage([me?.lang, local.get<string | null>("lang", null), launch.language, ...navigator.languages]);
  useUi.setState({ language });
  await Promise.all([setListener(me?.signed_in === true), openDownloads()]);
  void player.restore();
  void keepPage();
}

/** The network is back: opened without it the app took its listener for a guest. */
window.addEventListener("online", () => {
  void api
    .me()
    .then(async (me) => {
      queries.setQueryData(["me"], me);
      await setListener(me.signed_in);
      await queries.invalidateQueries();
    })
    .catch(() => {});
});

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: api.me, staleTime: 5 * 60_000 });
export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: api.settings, staleTime: Infinity });

export async function signOut(leave: () => Promise<void>) {
  await leave();
  setToken(null);
  miniSession.set(null);
  player.forget();
  await setListener(false);
  queries.setQueryData<Me>(["me"], { signed_in: false, name: "", identities: {}, chat: false });
  // all that was read as this person; not `me` and the like, which the open screen watches
  const everyones = ["me", "settings", "popular", "search"];
  queries.removeQueries({ predicate: ({ queryKey }) => !everyones.includes(String(queryKey[0])) });
}
