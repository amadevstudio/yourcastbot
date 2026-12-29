import type { components } from "./api-schema";
import { heardOf } from "./offline";

type Schemas = components["schemas"];
export type Settings = Schemas["Settings"];
export type Me = Schemas["Me"];
export type ShowCard = Schemas["ShowCard"];
export type ShowPage = Schemas["ShowPage"];
export type EpisodeCard = Schemas["EpisodeCard"];
export type EpisodeList = Schemas["EpisodeList"];
export type EpisodePage = Schemas["EpisodePage"];
export type SearchResult = Schemas["SearchResult"];
export type FoundEpisode = Schemas["FoundEpisode"];
export type Library = Schemas["Library"];
export type LatestEpisode = Schemas["LatestEpisode"];
export type Listening = Schemas["Listening"];
export type SendResult = Schemas["SendResult"];
export type AiState = Schemas["AiState"];
export type Answer = Schemas["Answer"];
export type Questions = Schemas["Questions"];
export type InChat = Schemas["InChat"];
export type Top = Schemas["Top"];
export type Advised = Schemas["Advised"];
export type ForYou = Schemas["ForYou"];
export type Genre = Schemas["Genre"];
/** The list of advised podcasts a show was followed from. */
export type AdviceSource = "similar" | "for_you";
export type AiKind = "summary" | "transcript";
export type AiChoices = Schemas["AiChoices"];
export type SummaryLength = AiState["length"];
export type Language = Schemas["LanguageChoice"]["lang"];
export type Line = Schemas["Span"][];
export type ProviderName = "telegram" | "google";

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`);
  }
}

/** A Mini App holds its session here, never in a cookie: inside web.telegram.org such a cookie is third-party. */
let token: string | null = null;
export const setToken = (value: string | null) => {
  token = value;
};

async function call<T>(method: string, path: string, body?: unknown, keepalive = false): Promise<T> {
  let answer: Response;
  try {
    // relative to <base>: the app's address is known to the server only
    answer = await fetch(new URL("api" + path, document.baseURI), {
      method,
      keepalive,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    heardOf(false);
    throw new ApiError(0); // no network
  }
  heardOf(true);
  if (!answer.ok) throw new ApiError(answer.status);
  return (answer.status === 204 ? undefined : await answer.json()) as T;
}

const episodePath = (show: string, episode: string) => `/shows/${show}/episodes/${episode}`;

export const api = {
  settings: () => call<Settings>("GET", "/settings"),
  me: () => call<Me>("GET", "/me"),
  setLanguage: (lang: Language) => call<Me>("PATCH", "/me", { lang }),
  aiChoices: () => call<AiChoices>("GET", "/me/ai"),
  chooseAi: (choice: Partial<Omit<AiChoices, "plan">>) => call<AiChoices>("PATCH", "/me/ai", choice),
  deleteAccount: () => call<void>("DELETE", "/me"),
  signInMiniApp: (init_data: string) => call<Schemas["Session"]>("POST", "/auth/miniapp", { init_data }),
  startSignIn: (provider: ProviderName, return_to: string, add: boolean) =>
    call<Schemas["Address"]>("POST", `/auth/${provider}/start`, { return_to, add }),
  signOut: (everywhere = false) => call<void>("POST", `/auth/sign-out?everywhere=${everywhere}`),
  popular: (lang: Language) => call<ShowCard[]>("GET", `/popular?lang=${lang}`),
  search: (q: string) => call<SearchResult>("GET", `/search?q=${encodeURIComponent(q)}`),
  show: (key: string) => call<ShowPage>("GET", `/shows/${key}`),
  episodes: (key: string, page: number, q: string, oldestFirst: boolean) =>
    call<EpisodeList>(
      "GET",
      `/shows/${key}/episodes?page=${page}&q=${encodeURIComponent(q)}&oldest_first=${oldestFirst}`,
    ),
  episode: (show: string, episode: string) => call<EpisodePage>("GET", episodePath(show, episode)),
  similar: (key: string, lang: Language) => call<Advised[]>("GET", `/shows/${key}/similar?lang=${lang}`),
  forYou: () => call<ForYou>("GET", "/for-you"),
  pickMore: () => call<Schemas["Picked"]>("POST", "/for-you/more"),
  adviceSeen: (shows: string[]) => call<void>("POST", "/for-you/seen", { shows }, true),
  notInterested: (show: string) => call<void>("PUT", `/for-you/hidden/${show}`),
  library: () => call<Library>("GET", "/library"),
  follow: (key: string, source?: AdviceSource) =>
    call<Schemas["FollowResult"]>("PUT", `/library/${key}${source ? `?source=${source}` : ""}`),
  followFeed: (url: string) => call<Schemas["FollowedFeed"]>("POST", "/library/feed", { url }),
  unfollow: (key: string) => call<void>("DELETE", `/library/${key}`),
  progress: () => call<Listening[]>("GET", "/progress"),
  saveProgress: (show: string, episode: string, body: Schemas["SaveProgress"]) =>
    call<void>("PUT", `/progress/${show}/${episode}`, body, true),
  send: (show: string, episode: string) => call<SendResult>("POST", episodePath(show, episode) + "/send"),
  ai: (show: string, episode: string, length?: SummaryLength) =>
    call<AiState>("GET", episodePath(show, episode) + "/ai" + (length ? `?length=${length}` : "")),
  askAi: (show: string, episode: string, kind: AiKind, length?: SummaryLength, redo = false) =>
    call<AiState>(
      "POST",
      `${episodePath(show, episode)}/ai?kind=${kind}${length ? `&length=${length}` : ""}${redo ? "&redo=true" : ""}`,
    ),
  cancelAi: (show: string, episode: string, kind: AiKind, length?: SummaryLength) =>
    call<AiState>("DELETE", `${episodePath(show, episode)}/ai?kind=${kind}${length ? `&length=${length}` : ""}`),
  fileAddress: (show: string, episode: string) =>
    call<Schemas["FileAddress"]>("GET", episodePath(show, episode) + "/file"),
  genres: (lang: Language, own: boolean) => call<Genre[]>("GET", `/top/genres?lang=${lang}&own=${own}`),
  top: (lang: Language, own: boolean, genre: number, page: number) =>
    call<Top>("GET", `/top?lang=${lang}&own=${own}&genre=${genre}&page=${page}`),
  transcript: (show: string, episode: string) =>
    call<Schemas["Transcript"]>("GET", episodePath(show, episode) + "/transcript"),
  /** An address for a link: the browser's cookie opens it. */
  transcriptFile: (show: string, episode: string) =>
    new URL(`api${episodePath(show, episode)}/transcript.txt`, document.baseURI).href,
  sendTranscript: (show: string, episode: string) =>
    call<Schemas["Sent"]>("POST", episodePath(show, episode) + "/transcript/send"),
  prepareShare: (show: string, episode?: string) =>
    call<Schemas["Prepared"]>("POST", `/shows/${show}/share${episode ? `?episode=${episode}` : ""}`),
  questions: () => call<Questions>("GET", "/questions"),
  ask: (show: string, episode: string | undefined, question: string) =>
    call<Answer>("POST", (episode ? episodePath(show, episode) : `/shows/${show}`) + "/ask", { question }),
  choose: (key: string, choice: Schemas["ShowChoice"]) => call<InChat>("PATCH", `/library/${key}`, choice),
};
