import { afterEach, beforeEach, expect, it, vi } from "vitest";

/** A Telegram that writes down what the app asks of it. */
const asked: string[] = [];
let active: (now: boolean) => void = () => {};
let version8 = true;

beforeEach(() => {
  asked.length = 0;
  version8 = true;
  vi.resetModules();
  vi.useFakeTimers();
  vi.stubGlobal("location", { hash: "#tgWebAppData=user%3D%257B%257D", href: "https://app.example/show/i5#x", pathname: "/" });
  vi.stubGlobal("document", { baseURI: "https://app.example/" });
  vi.doMock("@tma.js/sdk", () => {
    const part = new Proxy({}, { get: () => () => ({ then: () => {} }) });
    const shareMessage = Object.assign((id: string) => Promise.resolve(void asked.push("message " + id)), {
      isAvailable: () => version8,
    });
    return {
      init: () => {},
      backButton: part,
      viewport: part,
      swipeBehavior: part,
      themeParams: part,
      miniApp: {
        mount: () => {},
        ready: () => {},
        close: () => asked.push("close"),
        isActive: { sub: (listener: typeof active) => ((active = listener), () => (active = () => {})) },
      },
      openTelegramLink: () => asked.push("link"),
      shareURL: () => asked.push("share"),
      shareMessage,
    };
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function started() {
  const telegram = await import("./telegram");
  await telegram.startTelegram();
  return telegram;
}

it("shares through Telegram's own dialog and never closes the app for it", async () => {
  const telegram = await started();
  await telegram.share("An episode", "https://t.me/bot?start=x", async () => "p1");
  vi.runAllTimers();
  expect(asked).toEqual(["message p1"]);
});

it("shares the link where there is no such dialog, or no message for it", async () => {
  const telegram = await started();
  await telegram.share("An episode", "https://t.me/bot?start=x", async () => null);
  version8 = false;
  await telegram.share("An episode", "https://t.me/bot?start=x", async () => "p1");
  expect(asked).toEqual(["share", "share"]);
});

it("a chat folds the app away: closed only where Telegram left it in front", async () => {
  const telegram = await started();
  telegram.openTelegram("https://t.me/bot");
  active(false); // Android put it into its tabs
  active(true); // and the person came back at once
  vi.runAllTimers();
  expect(asked).toEqual(["link"]);
  telegram.showChat("https://t.me/bot", true); // something plays
  vi.runAllTimers();
  expect(asked).toEqual(["link", "link"]);
  telegram.showChat("https://t.me/bot", false);
  vi.runAllTimers();
  expect(asked).toEqual(["link", "link", "link", "close"]);
});

it("knows a Mini App from a browser, after a reload too", async () => {
  const session = new Map<string, string>();
  vi.stubGlobal("sessionStorage", {
    getItem: (key: string) => session.get(key) ?? null,
    setItem: (key: string, value: string) => session.set(key, value),
  });
  const opened = async (hash: string) => {
    vi.resetModules();
    vi.stubGlobal("location", { hash, href: "https://app.example/" + hash, pathname: "/" });
    return (await import("./telegram")).inTelegram;
  };
  expect(await opened("")).toBe(false);
  expect(await opened("#tgWebAppData=user%3D%257B%257D")).toBe(true);
  expect(await opened("")).toBe(true); // a reload has lost the launch parameters
  session.clear(); // another tab, a browser's
  expect(await opened("")).toBe(false);
});
