import { local } from "./utils";

/** Opened by Telegram as a Mini App: it puts the launch parameters into the address. A reload keeps the mark, not them. */
const launched = location.hash.includes("tgWebAppData=");
const MARK = "yc.telegram";

function marked(): boolean {
  try {
    if (launched) sessionStorage.setItem(MARK, "1");
    return sessionStorage.getItem(MARK) === "1";
  } catch {
    return launched;
  }
}

export const inTelegram = marked();

type Sdk = typeof import("@tma.js/sdk");
let sdk: Sdk | null = null;

export interface Launch {
  initData: string | null;
  language: string | null;
  person: string; // their Telegram id; '' in a browser
}

/** What Telegram signed for the server, as it is in the address: read before the SDK, which may refuse a launch
    it does not know (a new field, a newer Telegram). Signing in must not depend on that. */
function launchData(): Launch {
  const initData = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData");
  let user: { id?: number; language_code?: string } = {};
  try {
    user = JSON.parse(new URLSearchParams(initData ?? "").get("user") ?? "{}");
  } catch {
    /* the browser's language */
  }
  if (user.id) miniPerson.set(String(user.id));
  return { initData, language: user.language_code ?? null, person: miniPerson.get() ?? "unknown" };
}

/** The SDK is loaded here only: a page in a browser never downloads it. Without it the app works, plainer. */
export async function startTelegram(): Promise<Launch> {
  if (!inTelegram) return { initData: null, language: null, person: "" };
  const launch = launchData();
  const loaded = await import("@tma.js/sdk").catch(() => null);
  if (!loaded) return launch;
  quietly(() => {
    loaded.init();
    sdk = loaded;
  });
  if (!sdk) return launch;
  const { miniApp, themeParams, backButton, viewport, swipeBehavior } = loaded;
  quietly(() => miniApp.mount());
  quietly(() => themeParams.mount());
  quietly(() => backButton.mount());
  quietly(() => {
    void viewport.mount().then(() => {
      viewport.expand();
      viewport.bindCssVars();
    });
  });
  // a swipe down on the player must not close the app
  quietly(() => {
    swipeBehavior.mount();
    swipeBehavior.disableVertical();
  });
  return launch;
}

/** What an older Telegram does not support is left out, never an error. */
function quietly(run: () => void) {
  try {
    run();
  } catch {
    /* not supported here */
  }
}

/** The first screen is drawn: Telegram takes its placeholder away, no empty page between them. */
export const telegramReady = () => quietly(() => sdk?.miniApp.ready());

/** Whether Telegram is dark; null where it did not say, and in a browser. */
export const darkScheme = {
  get: () => (sdk?.themeParams.bgColor() ? sdk.themeParams.isDark() : null),
  sub: (changed: () => void) => sdk?.themeParams.isDark.sub(changed) ?? (() => {}),
};

/** Telegram's header with the phone's status bar over it, its background and its bottom bar: one with the page. */
export function paintTelegram(paper: string) {
  const { setHeaderColor, setBgColor, setBottomBarColor } = sdk?.miniApp ?? {};
  for (const set of [setHeaderColor, setBgColor, setBottomBarColor])
    if (set?.isAvailable()) quietly(() => set(paper as `#${string}`));
}

/** What the finger feels, inside Telegram. */
export function buzz(what: "tap" | "choice" | "done" | "wrong") {
  const haptic = sdk?.hapticFeedback;
  if (!haptic?.isSupported()) return;
  quietly(() => {
    if (what === "tap") haptic.impactOccurred("light");
    else if (what === "choice") haptic.selectionChanged();
    else haptic.notificationOccurred(what === "done" ? "success" : "error");
  });
}

/** Telegram's own Back button: shown while there is where to go back. */
export function telegramBack(shown: boolean, onBack: () => void): () => void {
  if (!sdk) return () => {};
  let off = () => {};
  quietly(() => {
    if (shown) {
      sdk!.backButton.show();
      off = sdk!.backButton.onClick(onBack);
    } else sdk!.backButton.hide();
  });
  return off;
}

/** A chat in Telegram, in front of the Mini App. */
export function openTelegram(url: string) {
  if (sdk) fold(() => sdk!.openTelegramLink(url));
  else window.open(url, "_blank", "noopener");
}

/** The chat with the bot, where something has just come. `keep`: rather the app over it than the app gone. */
export function showChat(url: string, keep: boolean) {
  if (sdk) fold(() => sdk!.openTelegramLink(url), keep);
}

/** The screen that is open, as a path from the app's address. */
export const here = () => location.href.slice(document.baseURI.length).split("#")[0];

const SETTLE = 900;

/** Telegram has no command to fold a Mini App away. Android does it by itself when the app asks for a chat; where the
    app is still in front a moment later it can only be closed, and opened again it stands where it was (comeBack). */
function fold(ask: () => void, keep = false) {
  const { isActive } = sdk!.miniApp;
  let folded = false;
  const off = isActive.sub((active) => {
    folded ||= !active;
  });
  quietly(ask);
  setTimeout(() => {
    off();
    if (folded || keep) return;
    local.set(LEFT, { path: here(), at: Date.now() });
    quietly(() => sdk!.miniApp.close());
  }, SETTLE);
}

const LEFT = "left";
const LEFT_FOR = 60 * 60_000;

/** Before the router reads the address: a Mini App closed by `fold` opens at the screen it was closed on. Opened at a
    show's page by the bot, it stays there. */
export function comeBack() {
  if (!launched) return;
  const left = local.get<{ path: string; at: number } | null>(LEFT, null);
  local.set(LEFT, null);
  const home = location.pathname + location.search === new URL(document.baseURI).pathname;
  if (left && home && Date.now() - left.at < LEFT_FOR)
    history.replaceState(null, "", new URL(left.path, document.baseURI).pathname + location.hash);
}

/** The person's own browser, out of Telegram. */
export function openBrowser(url: string) {
  if (sdk) quietly(() => sdk!.openLink(url));
  else window.open(url, "_blank", "noopener");
}

/** The device's share sheet, Telegram's inside Telegram, else the link copied (true: say so). `prepare` gives the id of
    the bot's message for Telegram's own dialog: the app folds away while a chat is chosen, and comes back. */
export async function share(title: string, url: string, prepare: () => Promise<string | null | undefined>): Promise<boolean> {
  if (sdk) {
    const message = sdk.shareMessage.isAvailable() ? await prepare().catch(() => null) : null;
    // it ends when the message is sent or the dialog is closed: neither is ours to tell
    if (message) void Promise.resolve(sdk.shareMessage(message)).catch(() => {});
    else fold(() => sdk!.shareURL(url, title));
    return false;
  }
  if (typeof navigator.share === "function") {
    await navigator.share({ title, url }).catch(() => {});
    return false;
  }
  await navigator.clipboard.writeText(url);
  return true;
}

/** Kept for a reload of the Mini App, which has no launch parameters any more. */
const forReload = (name: string) => ({
  get(): string | null {
    try {
      return sessionStorage.getItem(name);
    } catch {
      return null;
    }
  },
  set(value: string | null) {
    try {
      if (value) sessionStorage.setItem(name, value);
      else sessionStorage.removeItem(name);
    } catch {
      /* a reload will ask Telegram again */
    }
  },
});
/** The session: initData signs in once. */
export const miniSession = forReload("yc.session");
const miniPerson = forReload("yc.person");

export type Theme = "system" | "light" | "dark";
export const savedTheme = () => local.get<Theme>("theme", "system");
