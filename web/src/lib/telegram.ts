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
}

/** What Telegram signed for the server, as it is in the address: read before the SDK, which may refuse a launch
    it does not know (a new field, a newer Telegram). Signing in must not depend on that. */
function launchData(): Launch {
  const initData = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData");
  let language: string | null = null;
  try {
    language = JSON.parse(new URLSearchParams(initData ?? "").get("user") ?? "{}").language_code ?? null;
  } catch {
    /* the browser's language */
  }
  return { initData, language };
}

/** The SDK is loaded here only: a page in a browser never downloads it. Without it the app works, plainer. */
export async function startTelegram(): Promise<Launch> {
  if (!inTelegram) return { initData: null, language: null };
  const launch = launchData();
  const loaded = await import("@tma.js/sdk").catch(() => null);
  if (!loaded) return launch;
  quietly(() => {
    loaded.init();
    sdk = loaded;
  });
  if (!sdk) return launch;
  const { miniApp, backButton, viewport, swipeBehavior } = loaded;
  quietly(() => {
    miniApp.mount();
    miniApp.ready();
  });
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

/** A chat in Telegram; the Mini App folds away before it. */
export function openTelegram(url: string) {
  if (sdk) {
    quietly(() => sdk!.openTelegramLink(url));
    fold();
  } else window.open(url, "_blank", "noopener");
}

/** Newer Telegrams open their own screen under the Mini App and leave it on top: it goes, a moment after it asked. */
const fold = () => setTimeout(closeTelegram, 300);

/** Folds the Mini App away: what comes next is in the chat under it. In a browser nothing happens. */
export function closeTelegram() {
  if (sdk) quietly(() => sdk!.miniApp.close());
}

/** The person's own browser, out of Telegram. */
export function openBrowser(url: string) {
  if (sdk) quietly(() => sdk!.openLink(url));
  else window.open(url, "_blank", "noopener");
}

/** The device's share sheet, Telegram's inside Telegram, else the link copied (true: say so). */
export async function share(title: string, url: string): Promise<boolean> {
  if (sdk) {
    quietly(() => sdk!.shareURL(url, title));
    fold();
    return false;
  }
  if (typeof navigator.share === "function") {
    await navigator.share({ title, url }).catch(() => {});
    return false;
  }
  await navigator.clipboard.writeText(url);
  return true;
}

/** The Mini App's session for a reload: its initData signs in once. */
export const miniSession = {
  get(): string | null {
    try {
      return sessionStorage.getItem("yc.session");
    } catch {
      return null;
    }
  },
  set(token: string | null) {
    try {
      if (token) sessionStorage.setItem("yc.session", token);
      else sessionStorage.removeItem("yc.session");
    } catch {
      /* a reload will ask Telegram again */
    }
  },
};

export type Theme = "system" | "light" | "dark";
export const savedTheme = () => local.get<Theme>("theme", "system");
